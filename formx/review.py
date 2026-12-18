"""Adds a 'Review' sheet to the Excel: each patient's page image next to the key fields."""
import io
import os
import json


def _load_page(job, entry):
    """Straightened page if it can be detected, else the original photo (PIL image) or None."""
    path = entry.get("path")
    if not path:
        return None
    full = path if os.path.isabs(path) else os.path.join(job, path)
    with open(full, "rb") as f:
        data = f.read()
    try:
        from . import imaging
        im = imaging.open_image(data)
        try:
            quad = imaging.find_page(im)
            if quad is not None:
                return imaging.warp_page(im, quad)
        except Exception:
            pass
        return im
    except Exception:
        from PIL import Image, ImageOps
        im = Image.open(io.BytesIO(data))
        im.load()
        return ImageOps.exif_transpose(im).convert("RGB")


def add_review_sheet(xlsx_path, job, df, width=700, quality=70):
    """Open the Excel written by save_excel and add a 'Review' sheet (after 'Data'). Returns number of images added."""
    from openpyxl import load_workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Font, PatternFill

    try:
        with open(os.path.join(job, "manifest.json"), encoding="utf-8") as f:
            manifest = {m["id"]: m for m in json.load(f)}
    except Exception:
        manifest = {}

    wb = load_workbook(xlsx_path)
    if "Review" in wb.sheetnames:
        del wb["Review"]
    ws = wb.create_sheet("Review", 1)
    heads = ["sr_no", "name", "ec_no", "needs_verification", "flag_reason", "page image (compare with the Data sheet)"]
    ws.append(heads)
    for c in ws[1]:
        c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="D9E1F2")
    for col, w in zip("ABCDE", (8, 26, 12, 12, 48)):
        ws.column_dimensions[col].width = w
    ws.column_dimensions["F"].width = width / 7.0
    ws.freeze_panes = "A2"

    added = 0
    for _, r in df.iterrows():
        ws.append([None if str(r.get(k)) in ("<NA>", "nan", "None") else (int(r[k]) if k == "sr_no" else r.get(k))
                   for k in ("sr_no", "name", "ec_no", "needs_verification", "flag_reason")] + [None])
        row = ws.max_row
        for j in range(1, 6):
            ws.cell(row, j).alignment = Alignment(wrap_text=True, vertical="top")
        entry = manifest.get(str(r.get("image_id")))
        if not entry:
            continue
        try:
            im = _load_page(job, entry)
            if im is None:
                continue
            h = max(1, int(im.height * width / im.width))
            im = im.convert("RGB").resize((width, h))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=quality)
            buf.seek(0)
            xi = XLImage(buf)
            xi.width, xi.height = width, h
            ws.add_image(xi, f"F{row}")
            ws.row_dimensions[row].height = h * 0.75
            added += 1
        except Exception:
            ws.cell(row, 6).value = "image could not be loaded"
    wb.save(xlsx_path)
    return added


# ---------------------------------------------------------------------------
# Raw model output sheets (no images)
# ---------------------------------------------------------------------------
_META = {"needs_verification", "flag_reason", "source_file", "image_id", "flag_fields", "master_note"}
_NAD_TEXT = "No Abnormality Detected"


def _read_raw_rows(job):
    out = {}
    p = os.path.join(job, "rows.jsonl")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    out[r["image_id"]] = r
                except Exception:
                    continue
    return out


def _norm(x):
    if x is None or str(x) in ("<NA>", "nan", "None"):
        return ""
    return "".join(str(x).lower().split())


def add_raw_sheets(xlsx_path, job, df, thr=0.85, free_offset=0.15):
    """Adds 'Model raw' (values exactly as the model wrote them) and 'Confidence' (0-1 per value) after 'Data'.
    Red = confidence below the threshold. Yellow (Model raw only) = the code changed the value afterwards.
    Returns the number of rows written."""
    from openpyxl import load_workbook
    from openpyxl.styles import Font, PatternFill

    raws = _read_raw_rows(job)
    fields = [c for c in df.columns if c not in _META]
    extra = [k for k in ("page_ok", "signature_present")
             if any(k in (r.get("values") or {}) for r in raws.values())]
    free_text = {"accident_injury", "past_history", "personal_history", "addiction", "diet", "department",
                 "area_of_work", "measurement_notes", "nose_throat_remarks", "remarks", "name"}

    wb = load_workbook(xlsx_path)
    for name in ("Model raw", "Confidence"):
        if name in wb.sheetnames:
            del wb[name]
    head = PatternFill("solid", fgColor="D9E1F2")
    red, yellow = PatternFill("solid", fgColor="FF8A8A"), PatternFill("solid", fgColor="FFF2CC")
    sheets = {}
    for pos, name in enumerate(("Model raw", "Confidence"), start=1):
        ws = wb.create_sheet(name, pos)
        ws.append(["image_id", "source_file"] + fields + extra)
        for c in ws[1]:
            c.font, c.fill = Font(bold=True), head
        ws.freeze_panes = "C2"
        ws.column_dimensions["B"].width = 28
        sheets[name] = ws

    n = 0
    row = 1
    for _, r in df.iterrows():
        iid = str(r.get("image_id"))
        raw = raws.get(iid, {})
        vals, conf = raw.get("values") or {}, raw.get("conf") or {}
        out_v, out_c = [iid, r.get("source_file")], [iid, r.get("source_file")]
        for k in fields + extra:
            v = vals.get(k)
            out_v.append(v if isinstance(v, (str, int, float, bool)) or v is None else str(v))
            c = conf.get(k)
            out_c.append(c if isinstance(c, (int, float)) else None)
        sheets["Model raw"].append(out_v)
        sheets["Confidence"].append(out_c)
        row += 1
        for j, k in enumerate(fields + extra, start=3):
            c = conf.get(k)
            limit = thr - (free_offset if k in free_text else 0)
            low = isinstance(c, (int, float)) and vals.get(k) is not None and c < limit
            final = r.get(k) if k in r.index else None
            changed = (k in fields and _norm(vals.get(k)) != _norm(final)
                       and str(final) != _NAD_TEXT and _norm(vals.get(k)) != "")
            if low:
                sheets["Model raw"].cell(row, j).fill = red
                sheets["Confidence"].cell(row, j).fill = red
            elif changed:
                sheets["Model raw"].cell(row, j).fill = yellow
        n += 1
    for ws in sheets.values():
        for j in range(3, ws.max_column + 1):
            ws.column_dimensions[ws.cell(1, j).column_letter].width = 14
    wb.save(xlsx_path)
    return n
