
"""Fields, prompt, tolerant parsing, per-field confidence, validation, DataFrame and Excel export."""
import io
import os
import re
import json
import bisect
from datetime import date

import pandas as pd

from . import fixes as formfixes

EC_DIGITS = int(os.environ.get("FORMX_EC_DIGITS", "8"))  # EC numbers have this many digits; 0 disables the check

BASE_FIELD_SPEC = [
    ("sr_no", "serial number written at the TOP-RIGHT corner of the page, usually not circled (digits only)"),
    ("name", "Name"),
    ("ec_no", "EC NO (digits)"),
    ("exam_date", "Date of Examination, DD/MM/YYYY"),
    ("dob", "Date of Birth, DD/MM/YYYY"),
    ("age", "Age in years (digits only; the number before the sex letter)"),
    ("sex", "Sex: M or F (the letter written next to the age)"),
    ("department", "Department"),
    ("area_of_work", "Area of work"),
    ("date_of_joining", "Date of Joining, DD/MM/YYYY"),
    ("accident_injury", "H/o any Accident/Injury"),
    ("past_history", "Past History"),
    ("personal_history", "Personal history"),
    ("addiction", "Addiction (handwritten text on the Addiction/Diet line, excluding the diet)"),
    ("diet", "Diet"),
    ("height_cm", "Height (cm), digits only"),
    ("weight_kg", "Weight (Kg), digits only"),
    ("bp", "B.P. as sys/dia, e.g. 120/80, no units"),
    ("pulse", "Pulse, digits only"),
    ("spo2", "SPO2, digits only"),
    ("bmi", "BMI, digits only"),
    ("measurement_notes", "extra handwritten words near weight/BMI such as High or Too high"),
    ("far_R_noglass", "Far vision, Right, Without Glass"),
    ("far_L_noglass", "Far vision, Left, Without Glass"),
    ("near_R_noglass", "Near vision, Right, Without Glass"),
    ("near_L_noglass", "Near vision, Left, Without Glass"),
    ("far_R_glass", "Far vision, Right, With Glass"),
    ("far_L_glass", "Far vision, Left, With Glass"),
    ("near_R_glass", "Near vision, Right, With Glass"),
    ("near_L_glass", "Near vision, Left, With Glass"),
    ("color_vision", "Color vision"),
    ("teeth", "Teeth"),
    ("gums", "Gums"),
    ("tongue", "Tongue"),
    ("oral_cavity", "Oral cavity"),
    ("tonsils", "Tonsils"),
    ("nose_throat_remarks", "Remarks under Nose & Throat"),
    ("cvs", "Cardio Vascular System"),
    ("ecg", "ECG result written beside the Cardio Vascular System entry"),
    ("respiratory", "Respiratory system"),
    ("gi", "Gastro-Intestinal System"),
    ("cns", "Central Nervous System"),
    ("skeletal", "Skeletal System"),
    ("skin_genitals", "Skin and Genitals"),
    ("remarks", "Remarks / Observation"),
]
META_KEYS = ["page_ok", "signature_present"]
BASE_KEYS = {k for k, _ in BASE_FIELD_SPEC}
CUSTOM_PATH = os.environ.get("FORMX_CUSTOM_FIELDS") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "custom_fields.json")


def _load_custom():
    """Extra columns you define in formx/custom_fields.json (see README). Bad entries are ignored."""
    try:
        with open(CUSTOM_PATH, encoding="utf-8") as f:
            items = json.load(f)
    except Exception:
        return []
    out, seen = [], set()
    for it in items if isinstance(items, list) else []:
        key = str(it.get("key", "")).strip() if isinstance(it, dict) else ""
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,40}", key) and key not in BASE_KEYS | set(META_KEYS) | seen:
            out.append(dict(it, key=key))
            seen.add(key)
    return out


CUSTOM = _load_custom()
FIELD_SPEC = BASE_FIELD_SPEC + [(c["key"], str(c.get("description") or c["key"])) for c in CUSTOM]
FIELDS = [k for k, _ in FIELD_SPEC]
MANUAL_FIELDS = {c["key"] for c in CUSTOM if c.get("kind") == "manual"}
READ_SPEC = [(k, formfixes.DESC_OVERRIDES.get(k, d)) for k, d in FIELD_SPEC if k not in MANUAL_FIELDS]
READ_FIELDS = [k for k, _ in READ_SPEC]
ALL_KEYS = READ_FIELDS + META_KEYS

FREE_TEXT = {"accident_injury", "past_history", "personal_history", "addiction", "diet", "department",
             "area_of_work", "measurement_notes", "nose_throat_remarks", "remarks", "name"}
REQUIRED = ["sr_no", "name", "ec_no", "exam_date", "dob", "height_cm", "weight_kg", "bp", "pulse", "spo2"]
FREE_TEXT |= {c["key"] for c in CUSTOM if c.get("free_text")}
REQUIRED += [c["key"] for c in CUSTOM if c.get("required") and c["key"] not in MANUAL_FIELDS]

PROMPT = (
    "You are transcribing ONE page of a handwritten hospital form titled 'Physical History Form - "
    "Periodical Medical Check Up', photographed flat. The printed labels are fixed; transcribe ONLY the "
    "handwritten or filled-in values.\n"
    "Return ONE flat JSON object and nothing else. Use exactly these keys, in this order. Every value is a "
    "string, or null if the box is blank or contains only a dash.\n"
    "Rules: copy exactly what is written; never correct, guess or complete; keep abbreviations as written "
    "(NAD, N, K/C/O, DM, etc.); write ? for any single character you cannot read; dates as DD/MM/YYYY; "
    "numbers as digits only without units; do not repeat the printed labels.\n"
    "Keys:\n"
    + "\n".join(f'- "{k}": {d}' for k, d in READ_SPEC)
    + '\n- "page_ok": true if the whole form is visible, upright and readable, else false'
    + '\n- "signature_present": true if a signature is present at the bottom, else false'
    + formfixes.EXTRA_RULES
)


def build_prompt(hints=""):
    return PROMPT + (("\n" + hints) if hints else "")


_VAL = r'"(?:[^"\\]|\\.)*"|null|true|false|-?\d+(?:\.\d+)?'
_PAIR = re.compile(r'"([A-Za-z0-9_]+)"\s*:\s*(' + _VAL + ")")
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_BLANKS = {"", "-", "--", "---", "—", "–", "_", "null", "none"}


def parse_output(text):
    """Tolerant key/value extraction. Returns {key: (value, start, end)}; works even if the JSON is broken."""
    out = {}
    for m in _PAIR.finditer(text or ""):
        k = m.group(1)
        if k not in ALL_KEYS or k in out:
            continue
        raw = m.group(2)
        if raw.startswith('"'):
            try:
                val = json.loads(raw)
            except Exception:
                val = raw[1:-1]
        elif raw == "null":
            val = None
        elif raw in ("true", "false"):
            val = raw == "true"
        else:
            val = raw
        out[k] = (val, m.start(2), m.end(2))
    return out


def field_confidences(parsed, token_ends, probs):
    """Minimum token probability inside each value's character span."""
    conf = {}
    for k, (_, s, e) in parsed.items():
        i = bisect.bisect_right(token_ends, s)
        lo = None
        while i < len(token_ends):
            start = token_ends[i - 1] if i > 0 else 0
            if start >= e:
                break
            p = probs[i]
            lo = p if lo is None else min(lo, p)
            i += 1
        conf[k] = None if lo is None else round(float(lo), 4)
    return conf


def clean(v):
    if v is None or isinstance(v, bool):
        return v
    s = _CTRL.sub("", str(v))
    s = re.sub(r"\s+", " ", s).strip()
    return None if s.lower() in _BLANKS else s


NAD_TEXT = "No Abnormality Detected"
_NAD = re.compile(r"(?<![A-Za-z0-9])N[\s.\-]*A[\s.\-]*D(?![A-Za-z0-9])", re.I)
_NAD_ONLY = re.compile(r"[\s\-\u2013\u2014_.]*" + NAD_TEXT + r"[\s\-\u2013\u2014_.]*")
_ECG_N = re.compile(r"\s*(?:ECG)?[\s:\-\u2013\u2014()]*N[\s.\-\u2013\u2014)]*", re.I)
NO_NORMALISE = {"sr_no", "name", "ec_no", "exam_date", "dob", "age", "sex", "date_of_joining", "height_cm", "weight_kg",
                "bp", "pulse", "spo2", "bmi"}


def normalize(field, v):
    """N.AD / N A D / NAD -> 'No Abnormality Detected' (token only); ECG 'N' -> 'Normal'. Identifiers and numbers untouched."""
    if not isinstance(v, str) or field in NO_NORMALISE:
        if field == "sex" and isinstance(v, str):
            m = re.fullmatch(r"\s*(m|male|f|female)\.?\s*", v, re.I)
            return m.group(1)[0].upper() if m else v
        if field == "age" and isinstance(v, str):
            m = re.fullmatch(r"\s*(\d{1,3})\s*(?:y|yr|yrs|years?)?\.?\s*", v, re.I)
            return m.group(1) if m else v
        return v
    if field == "ecg" and _ECG_N.fullmatch(v):
        return "Normal"
    out = _NAD.sub(NAD_TEXT, v)
    return NAD_TEXT if _NAD_ONLY.fullmatch(out) else out


def to_int(s):
    m = re.search(r"\d+", str(s or ""))
    return int(m.group()) if m else None


def to_float(s):
    m = re.search(r"\d+(?:\.\d+)?", str(s or ""))
    return float(m.group()) if m else None


def pdate(s):
    if not s:
        return None
    m = re.fullmatch(r"\s*(\d{1,2})\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(\d{4})\s*", str(s))
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def age_on(dob, ref):
    return ref.year - dob.year - ((ref.month, ref.day) < (dob.month, dob.day))


def validate(v, today=None, skip=()):
    """v: dict of cleaned values. Returns list of (field, message)."""
    today = today or date.today()
    issues = []

    def add(f, msg):
        if f not in skip:
            issues.append((f, msg))

    for k in REQUIRED:
        if k not in skip and v.get(k) is None:
            add(k, "missing")
    for k in FIELDS:
        if k not in skip and isinstance(v.get(k), str) and "?" in v[k]:
            add(k, "unreadable character (?)")
    if v.get("sr_no") is not None and not re.fullmatch(r"\d{1,6}", str(v["sr_no"])):
        add("sr_no", "not a number")
    if v.get("ec_no") and not re.fullmatch(r"\d{%d}" % EC_DIGITS if EC_DIGITS else r"\d{5,10}", str(v["ec_no"])):
        add("ec_no", f"EC no should be {EC_DIGITS} digits" if EC_DIGITS else "EC no format")

    ex, dob, join = pdate(v.get("exam_date")), pdate(v.get("dob")), pdate(v.get("date_of_joining"))
    for f, d in (("exam_date", ex), ("dob", dob), ("date_of_joining", join)):
        if v.get(f) and d is None:
            add(f, "date not DD/MM/YYYY")
    if ex and not (date(2000, 1, 1) <= ex <= today.replace(year=today.year + 1)):
        add("exam_date", "date out of range")
    if ex and ex > today and (ex - today).days > 1:
        add("exam_date", "date in the future")
    if dob and ex:
        a = age_on(dob, ex)
        if not 14 <= a <= 90:
            add("dob", f"implausible age {a}")
        m = re.fullmatch(r"\d{1,3}", str(v.get("age") or ""))
        if m and int(m.group(0)) != a:
            add("age", f"age {m.group(0)} vs DOB-derived {a}")
            add("dob", "DOB/age mismatch")
    if v.get("age") and not re.fullmatch(r"\d{1,3}", str(v["age"])):
        add("age", "age not readable")
    if v.get("sex") and v["sex"] not in ("M", "F"):
        add("sex", "sex not M or F")
    if join and dob and (join.year - dob.year) < 14:
        add("date_of_joining", "joined before age 14")
    if join and ex and join > ex:
        add("date_of_joining", "joining after exam date")

    h, w, b = to_float(v.get("height_cm")), to_float(v.get("weight_kg")), to_float(v.get("bmi"))
    if h is not None and not 100 <= h <= 230:
        add("height_cm", "out of range")
    if w is not None and not 25 <= w <= 250:
        add("weight_kg", "out of range")
    if b is not None and not 10 <= b <= 70:
        add("bmi", "out of range")
    if h and w and b and 100 <= h <= 230:
        calc = w / (h / 100) ** 2
        if abs(calc - b) > 1.0:
            add("bmi", f"BMI mismatch (calculated {calc:.1f})")
            add("weight_kg", "check weight/height/BMI")
            add("height_cm", "check weight/height/BMI")
    bp = v.get("bp")
    if bp:
        m = re.fullmatch(r"\s*(\d{2,3})\s*/\s*(\d{2,3})\s*", str(bp))
        if not m:
            add("bp", "format should be sys/dia")
        else:
            s, d = int(m.group(1)), int(m.group(2))
            if not (70 <= s <= 260 and 40 <= d <= 150 and s > d):
                add("bp", "implausible value")
    p = to_float(v.get("pulse"))
    if p is not None and not 30 <= p <= 220:
        add("pulse", "out of range")
    sp = to_float(v.get("spo2"))
    if sp is not None and not 70 <= sp <= 100:
        add("spo2", "out of range")
    for c in CUSTOM:
        k = c["key"]
        val = v.get(k)
        if val is None or k in skip:
            continue
        try:
            if c.get("pattern") and not re.fullmatch(c["pattern"], str(val)):
                add(k, "format")
        except re.error:
            pass
        if c.get("min") is not None or c.get("max") is not None:
            x = to_float(val)
            if x is None or (c.get("min") is not None and x < c["min"]) or (c.get("max") is not None and x > c["max"]):
                add(k, "out of range")
    return issues


def evaluate(raw, thr=0.85, free_offset=0.15, default_exam_date=None, skip=(), today=None, fixes=None):
    """Turn a raw stored result into a flat, flagged row. Recomputed live so thresholds can change."""
    v = {k: clean((raw.get("values") or {}).get(k)) for k in FIELDS}
    old = clean((raw.get("values") or {}).get("age_sex"))
    if old and not v.get("age") and not v.get("sex"):
        m = re.match(r"\s*(\d{1,3})?\s*[/,\- ]*\s*([A-Za-z]+)?\s*$", old)
        if m:
            v["age"], v["sex"] = m.group(1), m.group(2)
    conf = dict(raw.get("conf") or {})
    if "age_sex" in conf:
        conf.setdefault("age", conf["age_sex"]); conf.setdefault("sex", conf["age_sex"])
    for k, m in (fixes or {}).items():
        if isinstance(v.get(k), str):
            v[k] = m.get(v[k].lower(), v[k])
    v = {k: normalize(k, x) for k, x in v.items()}
    v, fix_notes = formfixes.post_fix(v)
    if default_exam_date and v.get("exam_date") is None and "exam_date" not in skip:
        v["exam_date"] = default_exam_date
    issues = []
    status = raw.get("status", "ok")
    if status == "error":
        issues.append(("", f"ERROR: {raw.get('error')}"))
    elif status == "duplicate":
        issues.append(("", f"duplicate image of {raw.get('error')} (not processed)"))
    elif status == "page_not_found":
        issues.append(("", "page not detected - not processed"))
    else:
        issues += validate(v, today, skip)
        issues += [(f, m) for f, m in fix_notes if f not in skip]
        for k in FIELDS:
            c = conf.get(k)
            if k in skip or v.get(k) is None or c is None:
                continue
            limit = thr - (free_offset if k in FREE_TEXT else 0)
            if c < limit:
                issues.append((k, f"low confidence {c:.2f}"))
        if raw.get("page_ok") is False:
            issues.append(("", "model says page is incomplete/upside-down"))
        if raw.get("rotation"):
            issues.append(("", f"page auto-rotated {raw['rotation']} deg"))
        for n in raw.get("notes") or []:
            issues.append(("", n))
        if raw.get("verified"):
            issues = []
    row = {"sr_no": to_int(v.get("sr_no")) if v.get("sr_no") else None}
    row["needs_verification"] = bool(issues)
    row["flag_reason"] = "; ".join(f"{f}: {m}" if f else m for f, m in issues)
    for k in FIELDS[1:]:
        row[k] = v.get(k)
    row["source_file"] = raw.get("source_file")
    row["image_id"] = raw.get("image_id")
    row["flag_fields"] = ",".join(sorted({f for f, _ in issues if f}))
    row["_sha1"] = raw.get("sha1")
    return row


def build_dataframe(raws, thr=0.85, free_offset=0.15, default_exam_date=None, skip=(), fixes=None, sort_by="serial"):
    rows = [evaluate(r, thr, free_offset, default_exam_date, skip, fixes=fixes) for r in raws]
    cols = ["sr_no", "needs_verification", "flag_reason"] + FIELDS[1:] + ["source_file", "image_id", "flag_fields", "_sha1"]
    df = pd.DataFrame(rows, columns=cols)
    if df.empty:
        return df.drop(columns=["_sha1"]), {"missing_sr": [], "dup_sr": [], "dup_ec": []}

    def tag(mask, msg, field):
        for i in df.index[mask]:
            df.at[i, "needs_verification"] = True
            df.at[i, "flag_reason"] = "; ".join(x for x in (df.at[i, "flag_reason"], f"{field}: {msg}") if x)
            ff = set(filter(None, str(df.at[i, "flag_fields"] or "").split(",")))
            ff.add(field)
            df.at[i, "flag_fields"] = ",".join(sorted(ff))

    srs = df["sr_no"].astype("float")
    tag(df["sr_no"].notna() & df["sr_no"].duplicated(keep=False), "duplicate serial number", "sr_no")
    ec = df["ec_no"].astype("object")
    tag(ec.notna() & ec.duplicated(keep=False), "duplicate EC no", "ec_no")
    ex = df["exam_date"].dropna().astype(str)
    if len(ex) >= 3:
        usual, share = ex.value_counts().index[0], ex.value_counts().iloc[0] / len(ex)
        if share >= 0.5:
            tag(df["exam_date"].notna() & (df["exam_date"].astype(str) != usual), f"differs from the batch's usual date {usual}", "exam_date")
    present = sorted(int(x) for x in srs.dropna().unique())
    missing = []
    if present:
        have = set(present)
        missing = [n for n in range(1, max(present) + 1) if n not in have]
    dup_sr = sorted({int(x) for x in df.loc[df["sr_no"].duplicated(keep=False) & df["sr_no"].notna(), "sr_no"]})
    dup_ec = sorted({str(x) for x in ec[ec.notna() & ec.duplicated(keep=False)]})
    if sort_by == "source":   # keep the order the pages were read: files as given, pages in order
        df["_k"] = pd.to_numeric(df["image_id"], errors="coerce")
        df = df.sort_values(["_k"], na_position="last", kind="stable")
    else:
        df["_k"] = srs
        df = df.sort_values(["_k", "source_file"], na_position="last", kind="stable")
    df = df.drop(columns=["_k", "_sha1"]).reset_index(drop=True)
    df["sr_no"] = df["sr_no"].astype("Int64")
    return df, {"missing_sr": missing, "dup_sr": dup_sr, "dup_ec": dup_ec}


def _cell(x, col):
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    if pd.isna(x):
        return None
    if col == "sr_no":
        return int(x)
    if isinstance(x, (bool,)) or str(type(x)).endswith("bool_'>"):
        return bool(x)
    if isinstance(x, (int, float)):
        return x
    return ILLEGAL_CHARACTERS_RE.sub("", str(x))


def to_excel(df, summary=None, meta=None):
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill, Font
    from openpyxl.utils import get_column_letter

    light, strong = PatternFill("solid", fgColor="FFC7CE"), PatternFill("solid", fgColor="FF8A8A")
    head = PatternFill("solid", fgColor="D9E1F2")
    cols = list(df.columns)

    def put(ws, name, data):
        ws.title = name
        ws.append(cols)
        for c in ws[1]:
            c.font, c.fill = Font(bold=True), head
        row = 1
        for _, r in data.iterrows():
            vals = [_cell(r[c], c) for c in cols]
            ws.append(vals)
            row += 1
            for j, x in enumerate(vals, 1):
                if isinstance(x, str):
                    ws.cell(row, j).data_type = "s"
            if bool(r["needs_verification"]):
                flagged = set(filter(None, str(r["flag_fields"] or "").split(",")))
                for j, c in enumerate(cols, 1):
                    ws.cell(row, j).fill = strong if c in flagged else light
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
        for j, c in enumerate(cols, 1):
            width = max([len(str(c))] + [len(str(x)) for x in data[c].head(300).tolist() if x is not None])
            ws.column_dimensions[get_column_letter(j)].width = min(max(width + 2, 8), 60)

    wb = Workbook()
    put(wb.active, "Data", df)
    put(wb.create_sheet(), "Flagged only", df[df["needs_verification"]])
    s = wb.create_sheet("Summary")
    s.append(["Rows", len(df)])
    s.append(["Need verification", int(df["needs_verification"].sum()) if len(df) else 0])
    if summary:
        s.append(["Missing serial numbers", ", ".join(map(str, summary.get("missing_sr", []))) or "none"])
        s.append(["Duplicate serial numbers", ", ".join(map(str, summary.get("dup_sr", []))) or "none"])
        s.append(["Duplicate EC numbers", ", ".join(map(str, summary.get("dup_ec", []))) or "none"])
    for k, val in (meta or {}).items():
        s.append([k, str(val)])
    s.append(["Colours", "light red = row needs verification; darker red = the cell(s) responsible"])
    s.append(["How to improve the system", "Fix wrong values on the Data sheet, save, and upload this file in the notebook "
              "(step 'Learn from corrected Excel'). Do not delete the image_id column or the hidden _original sheet."])
    s.column_dimensions["A"].width = 28
    s.column_dimensions["B"].width = 80
    o = wb.create_sheet("_original")
    ocols = ["image_id"] + FIELDS + ["needs_verification"]
    o.append(ocols)
    orow = 1
    for _, r in df.iterrows():
        vals = [_cell(r[c], c) for c in ocols]
        o.append(vals)
        orow += 1
        for j, x in enumerate(vals, 1):
            if isinstance(x, str):
                o.cell(orow, j).data_type = "s"
    o.sheet_state = "hidden"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
