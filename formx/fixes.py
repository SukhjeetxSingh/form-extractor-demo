"""Form-specific prompt rules and post-read corrections. Pure Python: no GPU, no pandas."""
import re
from difflib import get_close_matches

NAD = "No Abnormality Detected"
BRACKET_FILL = True  # one NAD beside a bracket -> copy to every blank system row. Set False to disable.

FAR_FIELDS = ["far_R_noglass", "far_L_noglass", "far_R_glass", "far_L_glass"]
NEAR_FIELDS = ["near_R_noglass", "near_L_noglass", "near_R_glass", "near_L_glass"]
SYSTEMS = ["cvs", "respiratory", "gi", "cns", "skeletal", "skin_genitals"]
SNELLEN_DEN = {4, 5, 6, 9, 12, 18, 24, 36, 60}
NEAR_SIZES = {5, 6, 8, 10, 12, 14, 18, 24, 36, 48}
FAR_EXTRA = {"CF", "FC", "HM", "PL", "NPL", "6/6P", "6/9P", "6/12P", "6/18P"}

_FAR_DESC = "Far vision, {eye} eye, row '{row}'. Snellen like 6/6, 6/9, 6/12, 6/18, 6/24, 6/36 (top number is always 6)."
_NEAR_DESC = "Near vision, {eye} eye, row '{row}'. Written as N then a number: N6, N8, N10, N12."
_GLASS = " This is the SECOND row of the eye table: a dash or blank means null. NEVER copy the Without Glass value."
_NOGLASS = " A dash or blank means null."

DESC_OVERRIDES = {
    "sr_no": "the handwritten serial number in the TOP-RIGHT corner of the page, 1 to 4 digits. It is usually NOT circled and its exact position varies. It is NOT the EC number",
    "age": "Age in years (digits only). If written like 49/M, the age is 49",
    "sex": "Sex: M or F, ONLY if a letter is actually written (usually after the age, like 49/M). If only the age is written return null. Never guess",
    "area_of_work": "Area of work (text on that row only; it is never the age or sex)",
    "accident_injury": "text written on the 'H/o any Accident/Injury' row only (null if only a dash)",
    "past_history": "text written on the 'Past History' row only (null if only a dash)",
    "personal_history": "text written on the 'Personal history' row only (null if only a dash)",
    "diet": "Diet, written to the right of Addiction: veg, non-veg or mix",
    "bmi": "BMI, the number only (e.g. 19). Ignore the unit kg/m2 and any circle or tick. null if the BMI box is empty. NEVER calculate it",
    "measurement_notes": "extra handwritten WORDS near weight/BMI such as High or Too high. Never a number or the unit kg/m2",
    "far_R_noglass": _FAR_DESC.format(eye="Right", row="Without Glass") + _NOGLASS,
    "far_L_noglass": _FAR_DESC.format(eye="Left", row="Without Glass") + _NOGLASS,
    "near_R_noglass": _NEAR_DESC.format(eye="Right", row="Without Glass") + _NOGLASS,
    "near_L_noglass": _NEAR_DESC.format(eye="Left", row="Without Glass") + _NOGLASS,
    "far_R_glass": _FAR_DESC.format(eye="Right", row="With Glass") + _GLASS,
    "far_L_glass": _FAR_DESC.format(eye="Left", row="With Glass") + _GLASS,
    "near_R_glass": _NEAR_DESC.format(eye="Right", row="With Glass") + _GLASS,
    "near_L_glass": _NEAR_DESC.format(eye="Left", row="With Glass") + _GLASS,
}

EXTRA_RULES = (
    "\nLayout rules:\n"
    "- Top block rows, top to bottom: Accident/Injury, Past History, Personal history, Addiction/Diet. "
    "An entry belongs only to the row it is written on. A row with only a dash is null. "
    "Never write NAD on a row unless NAD is really written on that row.\n"
    "- Eye table rows: 1 Without Glass, 2 With Glass, 3 Color vision. A dash in a cell means null.\n"
    "- System rows (Cardio Vascular ... Skin and Genitals): if ONE entry such as NAD is written beside a "
    "hand-drawn bracket that covers several rows, repeat that entry in every row the bracket covers. "
    "Extra text written next to the bracket (for example a complaint) goes in the row it sits beside.\n"
    "- Empty boxes are null. Do not calculate, infer or copy values from other boxes."
)


def _s(x):
    return x if isinstance(x, str) and x.strip() else None


def fix_far(val):
    s = re.sub(r"\s+", "", val.upper())
    if s in FAR_EXTRA:
        return s, None
    m = re.fullmatch(r"(\d)/(\d{1,3})P?", s)
    if m:
        num, den = int(m.group(1)), int(m.group(2))
        if den in SNELLEN_DEN:
            if num == 6:
                return s, None
            if num in (5, 8, 0, 4):
                return f"6/{den}", f"corrected {val!r} to 6/{den}"
    return val, f"{val!r} is not a standard far-vision value"


def fix_near(val):
    s = re.sub(r"[\s/.\-]+", "", val.upper())
    if re.fullmatch(r"N\d{1,2}", s) and int(s[1:]) in NEAR_SIZES:
        return s, None
    t = "N" + s[1:] if s.startswith("M") else s
    if t.startswith("N"):
        t = "N" + t[1:].translate(str.maketrans({"G": "6", "E": "8", "B": "8", "S": "5", "O": "0", "I": "1", "L": "1", "Z": "2"}))
        if re.fullmatch(r"N\d{1,2}", t):
            if int(t[1:]) in NEAR_SIZES:
                return t, f"corrected {val!r} to {t}"
            if len(t) == 3 and t[1] == "1" and int(t[2]) in NEAR_SIZES:
                return "N" + t[2], f"corrected {val!r} to N{t[2]}"
    return val, f"{val!r} is not a standard near-vision value"


def fix_diet(val):
    s = val.strip().lower().rstrip(".")
    if s in ("veg", "vegetarian"):
        return "Veg", None
    if s in ("wg", "vg", "vcg", "weg", "vag", "veq", "ve"):
        return "Veg", f"diet corrected from {val!r} to Veg"
    if re.fullmatch(r"non[\s\-]*veg(etarian)?|nv", s):
        return "Non-veg", None
    if s in ("mix", "mixed"):
        return "Mix", None
    m = get_close_matches(s, ["veg", "non-veg", "mix", "egg"], n=1, cutoff=0.6)
    if m:
        return m[0].capitalize(), f"diet corrected from {val!r} to {m[0].capitalize()}"
    return val, None


_AGE_SEX = re.compile(r"\s*(\d{1,3})\s*[/,\-\s]\s*([MFmf])[A-Za-z]*\.?\s*")


def post_fix(v):
    """v: dict of cleaned+normalised values. Returns (v, [(field, message)]). Original dict is not modified."""
    v = dict(v)
    issues = []

    def note(f, m):
        issues.append((f, m))

    sr, ec = _s(v.get("sr_no")), _s(v.get("ec_no"))
    if sr:
        digits = re.sub(r"\D", "", sr)
        if len(digits) > 4 or (ec and digits == re.sub(r"\D", "", ec)):
            v["sr_no"] = None
            note("sr_no", "looks like the EC number, not the serial number")
        elif digits:
            v["sr_no"] = digits

    a = _s(v.get("age"))
    if a:
        m = _AGE_SEX.fullmatch(a)
        if m:
            v["age"] = m.group(1)
            if not _s(v.get("sex")):
                v["sex"] = m.group(2).upper()

    w = _s(v.get("area_of_work"))
    if w:
        m = _AGE_SEX.fullmatch(w)
        if m or (re.fullmatch(r"\d{1,3}", w) and w == str(v.get("age") or "")):
            if m:
                if not _s(v.get("age")):
                    v["age"] = m.group(1)
                if not _s(v.get("sex")):
                    v["sex"] = m.group(2).upper()
            v["area_of_work"] = None
            note("area_of_work", "age/sex text removed from area of work")

    mn = _s(v.get("measurement_notes"))
    if mn and re.fullmatch(r"[\d\s.]*kg\s*/?\s*m\s*[\u00b22]?\.?", mn, re.I):
        v["measurement_notes"] = None

    d = _s(v.get("diet"))
    if d:
        v["diet"], n = fix_diet(d)
        if n:
            note("diet", n)

    for k in FAR_FIELDS + NEAR_FIELDS:
        x = _s(v.get(k))
        if x:
            v[k], n = (fix_far if k in FAR_FIELDS else fix_near)(x)
            if n:
                note(k, n)

    for side in ("R", "L"):
        for kind in ("far", "near"):
            a_, b_ = v.get(f"{kind}_{side}_noglass"), v.get(f"{kind}_{side}_glass")
            if a_ and b_ and a_ == b_:
                note(f"{kind}_{side}_glass", "same as the Without Glass cell - check it was not copied")

    if BRACKET_FILL:
        vals = [v.get(k) for k in SYSTEMS] + [v.get("remarks")]
        if any(x == NAD for x in vals):
            for k in SYSTEMS:
                if not _s(v.get(k)):
                    v[k] = NAD
    return v, issues
