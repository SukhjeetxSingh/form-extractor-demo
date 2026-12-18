
"""Human-in-the-loop learning: corrections -> vocabulary hints + learned fixes + accuracy report.
Only NON-identifying clinical vocabulary is ever stored in knowledge.json."""
import io
import os
import json
import time
import hashlib
from collections import Counter
from datetime import datetime, date

import pandas as pd

from . import core, config, jobs

KNOW_PATH = os.path.join(config.ROOT, "formx", "knowledge.json")
LEARN_FIELDS = [f for f in core.FIELDS if f not in (
    "sr_no", "name", "ec_no", "exam_date", "dob", "age", "sex", "date_of_joining", "height_cm", "weight_kg", "bp", "pulse",
    "spo2", "bmi", "remarks", "past_history", "personal_history", "addiction", "accident_injury", "nose_throat_remarks",
    "measurement_notes", "department", "area_of_work")]
LEARN_FIELDS += [c["key"] for c in core.CUSTOM if c.get("learn") and c["key"] not in core.MANUAL_FIELDS]
MIN_PAIR_COUNT = 3


def load():
    try:
        with open(KNOW_PATH, encoding="utf-8") as f:
            k = json.load(f)
    except Exception:
        k = {}
    k.setdefault("vocab", {})
    k.setdefault("fixes", {})
    k.setdefault("seen_jobs", [])
    k.setdefault("forms_verified", 0)
    return k


def hints(top=8):
    k = load()
    lines = []
    for f in LEARN_FIELDS:
        vals = sorted(k["vocab"].get(f, {}).items(), key=lambda kv: -kv[1])[:top]
        if vals:
            lines.append(f'- {f}: {", ".join(v for v, _ in vals)}')
    if not lines:
        return ""
    return ("Values often seen on earlier forms (use one ONLY if it matches what is actually written; "
            "otherwise copy the handwriting exactly):\n" + "\n".join(lines))


def _read_jsonl(path):
    out = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
    return out


def corrections(job):
    return _read_jsonl(os.path.join(job, "corrections.jsonl"))


def verified_ids(job):
    return set(jobs.read_json(os.path.join(job, "verified.json"), []))


def save_correction(job, image_id, edits, model_values):
    """edits: {field: new_value or None}. Marks the row verified."""
    with open(os.path.join(job, "corrections.jsonl"), "a", encoding="utf-8") as f:
        for fld, new in edits.items():
            old = core.clean(model_values.get(fld))
            new = core.clean(new)
            if old != new:
                f.write(json.dumps({"image_id": image_id, "field": fld, "model_value": old, "corrected_value": new,
                                    "t": time.time()}, ensure_ascii=False) + "\n")
    ids = verified_ids(job) | {image_id}
    jobs.write_json(os.path.join(job, "verified.json"), sorted(ids))


def apply(job, raws):
    """Return (patched raws, corrections, verified ids). Latest correction per field wins; corrected values get conf 1.0."""
    corr, ver = corrections(job), verified_ids(job)
    patch = {}
    for c in corr:
        patch.setdefault(c["image_id"], {})[c["field"]] = c["corrected_value"]
    out = []
    for r in raws:
        r = dict(r)
        r["values"], r["conf"] = dict(r.get("values") or {}), dict(r.get("conf") or {})
        for fld, val in patch.get(r["image_id"], {}).items():
            r["values"][fld], r["conf"][fld] = val, 1.0
        if r["image_id"] in ver:
            r["verified"] = True
        out.append(r)
    return out, corr, ver


def accuracy(raws, corr, ver):
    reviewed = [r for r in raws if r["image_id"] in ver]
    n = len(reviewed)
    cnt = Counter(c["field"] for c in corr if c["image_id"] in ver)
    rows = [{"field": f, "forms_reviewed": n, "corrected": cnt.get(f, 0),
             "error_rate_%": round(100 * cnt.get(f, 0) / n, 1) if n else None} for f in core.FIELDS]
    return pd.DataFrame(rows).sort_values("error_rate_%", ascending=False, na_position="last").reset_index(drop=True)


def updated_knowledge(job_id, patched_raws, corr, base=None):
    """Returns a NEW knowledge dict (not written). Safe to call repeatedly: each job is counted once."""
    k = base if base is not None else load()
    if job_id in k["seen_jobs"]:
        return k
    for r in patched_raws:
        if not r.get("verified"):
            continue
        for f in LEARN_FIELDS:
            v = core.normalize(f, core.clean((r.get("values") or {}).get(f)))
            if v:
                k["vocab"].setdefault(f, {})
                k["vocab"][f][v] = k["vocab"][f].get(v, 0) + 1
        k["forms_verified"] += 1
    pairs = Counter((c["field"], (c["model_value"] or "").lower(), c["corrected_value"]) for c in corr
                    if c["field"] in LEARN_FIELDS and c.get("model_value") and c.get("corrected_value"))
    for (f, wrong, right), n in pairs.items():
        if n >= MIN_PAIR_COUNT:
            k["fixes"].setdefault(f, {})[wrong] = right
    k["seen_jobs"].append(job_id)
    return k


def norm_cell(x, field=None):
    """Excel may turn typed values into numbers/dates; bring everything back to the form's text style."""
    if x is None or isinstance(x, bool):
        return x
    if field:
        return core.normalize(field, norm_cell(x))
    if isinstance(x, (datetime, date)):
        return x.strftime("%d/%m/%Y")
    if isinstance(x, float) and x.is_integer():
        x = int(x)
    return core.clean(x)


def _table(ws):
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return [], []
    return [str(h).strip() if h is not None else "" for h in rows[0]], rows[1:]


def import_corrected(data, mark_all_verified=True):
    """Compare a hand-corrected export with the model output stored inside the same workbook.
    Works days later, in any session: the original model values travel inside the file (hidden sheet _original)."""
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), data_only=True)
    if "Data" not in wb.sheetnames or "_original" not in wb.sheetnames:
        raise ValueError("This is not an export from this app (sheets 'Data' and '_original' are required).")
    job = None
    if "Summary" in wb.sheetnames:
        for r in wb["Summary"].iter_rows(values_only=True):
            if r and r[0] == "job" and len(r) > 1:
                job = str(r[1])
    job = job or "file-" + hashlib.sha1(data).hexdigest()[:10]
    eh, erows = _table(wb["Data"])
    oh, orows = _table(wb["_original"])
    if "image_id" not in eh or "image_id" not in oh:
        raise ValueError("The image_id column was deleted from the Data sheet; it is needed to match rows.")
    edited, original = {}, {}
    for r in erows:
        d = dict(zip(eh, r))
        if d.get("image_id") not in (None, ""):
            edited[str(d["image_id"])] = d
    for r in orows:
        d = dict(zip(oh, r))
        if d.get("image_id") not in (None, ""):
            original[str(d["image_id"])] = d
    corr, raws, changed_rows = [], [], 0
    for iid, o in original.items():
        e = edited.get(iid)
        if e is None:
            continue
        vals, changed = {}, False
        for f in core.FIELDS:
            if f not in eh:
                continue
            nv = norm_cell(e.get(f), f)
            vals[f] = nv
            if f in core.MANUAL_FIELDS or f not in oh:
                continue
            ov = norm_cell(o.get(f), f)
            if str(ov) != str(nv):
                changed = True
                corr.append({"image_id": iid, "field": f, "model_value": ov, "corrected_value": nv})
        changed_rows += changed
        was_flagged = bool(o.get("needs_verification"))
        raws.append({"image_id": iid, "values": vals, "verified": bool(mark_all_verified or changed or was_flagged)})
    stats = {"rows_exported": len(original), "rows_in_file": len(edited), "rows_changed": changed_rows,
             "fields_changed": len(corr), "rows_deleted": len(set(original) - set(edited)),
             "rows_unknown": len(set(edited) - set(original))}
    return {"job": job, "raws": raws, "corrections": corr, "stats": stats}
