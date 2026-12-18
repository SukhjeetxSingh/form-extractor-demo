import io
import os
import re
import sys
import glob
import json

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import pandas as pd
import streamlit as st
from openpyxl.styles import PatternFill

from formx import core
from make_samples import build_samples
from synth import make_form

SAMPLES = os.path.join(HERE, "samples")
IMG_EXT = (".png", ".jpg", ".jpeg")
NUM_IN_NAME = re.compile(r"form_(\d+)", re.I)
RESULT_NAME = re.compile(r"form_(\d+)\.(?:png|jpe?g)$", re.I)

st.set_page_config(page_title="Medical Form Extractor - Demo", layout="wide")
st.title("Medical form extractor - demo")


def find_images():
    """Map form number -> image path. Accepts form_01.png, xyz_form_3.jpg, anything containing form_<number>."""
    found = {}
    for p in sorted(glob.glob(os.path.join(SAMPLES, "*"))):
        name = os.path.basename(p)
        if not name.lower().endswith(IMG_EXT):
            continue
        m = NUM_IN_NAME.search(name)
        if not m:
            continue
        n = int(m.group(1))
        exact = re.fullmatch(r"form_\d+\.\w+", name, re.I) is not None
        if n not in found or exact:
            found[n] = p
    return found


@st.cache_data
def load():
    tp = os.path.join(SAMPLES, "truth.json")
    truth = json.load(open(tp, encoding="utf-8")) if os.path.exists(tp) else build_samples()
    rp = os.path.join(HERE, "results.json")
    results = json.load(open(rp, encoding="utf-8")) if os.path.exists(rp) else None
    return truth, results


truth, results = load()
images = find_images()

by_form = {}
for r in results or []:
    m = RESULT_NAME.search(str(r.get("source_file", "")))
    if m:
        by_form[int(m.group(1))] = r
REAL = bool(by_form)


@st.cache_data
def image_bytes(i, path):
    if path and os.path.exists(path):
        return open(path, "rb").read()
    buf = io.BytesIO()
    make_form(truth[i], seed=100 + i).save(buf, "PNG")
    return buf.getvalue()


if REAL:
    st.info(
        "Every input here is a synthetic, computer-drawn imitation of messy handwriting with fictional people. "
        "The output column is the real result of the Qwen3-VL vision model run once on a Colab T4 GPU. The app itself "
        "runs no model and accepts no uploads. Mistakes are left in on purpose."
    )
else:
    st.warning("Demo mode: no model results are bundled yet, so the output shown is the data each synthetic form was drawn from.")
if len(images) < len(truth):
    st.caption("Some sample images are not in the repo, so plain-font versions are drawn on the fly.")


def norm(x):
    s = re.sub(r"[^a-z0-9?]", "", str(x or "").lower())
    return {"nad": "noabnormalitydetected", "n": "normal"}.get(s, s)


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def check(row):
    reasons, cells = [], set()
    for k in core.REQUIRED:
        if not row.get(k):
            reasons.append(f"missing {k}")
            cells.add(k)
    for k, val in row.items():
        if isinstance(val, str) and "?" in val and k not in cells:
            reasons.append(f"unreadable character in {k}")
            cells.add(k)
    h, w, b = num(row.get("height_cm")), num(row.get("weight_kg")), num(row.get("bmi"))
    if h and w and b and abs(w / ((h / 100) ** 2) - b) > 1.5:
        reasons.append(f"BMI {b:g} does not match weight/height ({w / ((h / 100) ** 2):.1f})")
        cells |= {"bmi", "weight_kg", "height_cm"}
    try:
        s, d = (int(x) for x in str(row.get("bp")).split("/"))
        if not (70 <= s <= 250 and 40 <= d <= 150):
            raise ValueError
    except ValueError:
        if "bp" not in cells:
            reasons.append("BP format or range")
            cells.add("bp")
    ec = str(row.get("ec_no") or "")
    if core.EC_DIGITS and not (ec.isdigit() and len(ec) == core.EC_DIGITS):
        reasons.append(f"EC no should be {core.EC_DIGITS} digits")
        cells.add("ec_no")
    return "; ".join(reasons), cells


def output_for(i):
    if REAL:
        r = by_form.get(i + 1)
        if r and r.get("status") == "ok":
            return {k: ("" if v is None else str(v)) for k, v in (r.get("values") or {}).items()}
        return None
    return {k: str(v) for k, v in truth[i].items()}


outs = [output_for(i) for i in range(len(truth))]
fields = [k for k in core.FIELDS if any(k in t for t in truth)]
cmp_keys = [k for k in fields if k != "signature_present"]
flags, reasons, wrong = [], [], []
correct = total = 0
for i, t in enumerate(truth):
    o = outs[i]
    if o is None:
        flags.append({"read"})
        reasons.append("model could not read this page")
        wrong.append(set())
        continue
    rs, cs = check(o)
    flags.append(cs)
    reasons.append(rs)
    wr = {k for k in cmp_keys if t.get(k) and norm(o.get(k)) != norm(t.get(k))}
    wrong.append(wr)
    n_fields = sum(1 for k in cmp_keys if t.get(k))
    total += n_fields
    correct += n_fields - len(wr)

tab_demo, tab_all, tab_schema, tab_about = st.tabs(["Input vs output", "All forms", "Field schema", "How it works"])

with tab_demo:
    i = st.selectbox("Choose a sample form", range(len(truth)),
                     format_func=lambda k: f"Form {k + 1}" + ("  (flagged)" if flags[k] else ""))
    left, right = st.columns([3, 2])
    img_path = images.get(i + 1)
    img = image_bytes(i, img_path)
    ext = os.path.splitext(img_path)[1].lower() if img_path else ".png"
    with left:
        st.subheader("Input: messy handwritten form")
        st.image(img, use_container_width=True)
        st.download_button("Download this sample form", img, f"sample_form_{i + 1}{ext}",
                           "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png")
    with right:
        st.subheader("Output: extracted row")
        o = outs[i] or {}
        rows = [{"field": k, "model output": o.get(k, ""), "what was written": str(truth[i].get(k, "") or "")} for k in cmp_keys]
        out = pd.DataFrame(rows)

        def sty(r):
            c = ""
            if r["field"] in flags[i]:
                c = "background-color: #ff7c80"
            elif r["field"] in wrong[i]:
                c = "background-color: #ffd89b"
            return [c] * 3
        st.dataframe(out.style.apply(sty, axis=1), use_container_width=True, height=520, hide_index=True)
        st.caption("Red = flagged for human check. Orange = the model's value differs from what was written.")
        if reasons[i]:
            st.error("Flagged for human check: " + reasons[i])
        else:
            st.success("No flags raised: row is likely correct.")

with tab_all:
    c1, c2, c3 = st.columns(3)
    c1.metric("Forms", len(truth))
    c2.metric("Flagged for human check", sum(1 for f in flags if f))
    if REAL and total:
        c3.metric("Field accuracy vs what was written", f"{100 * correct / total:.1f}%")
    df = pd.DataFrame([{k: (outs[j] or {}).get(k, "") for k in fields} for j in range(len(truth))])
    df["flag_reason"] = reasons

    def style(row):
        cells = flags[row.name]
        return ["background-color: #ff7c80" if c in cells else ("background-color: #ffc7ce" if cells else "") for c in df.columns]
    st.dataframe(df.style.apply(style, axis=1), use_container_width=True, height=420)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        df.to_excel(xw, sheet_name="Data", index=False)
        ws = xw.sheets["Data"]
        light, dark = PatternFill("solid", fgColor="FFC7CE"), PatternFill("solid", fgColor="FF7C80")
        cols = list(df.columns)
        for j, cells in enumerate(flags):
            if cells:
                for c in range(1, len(cols) + 1):
                    ws.cell(row=j + 2, column=c).fill = light
                for k in cells:
                    if k in cols:
                        ws.cell(row=j + 2, column=cols.index(k) + 1).fill = dark
    st.download_button("Download review Excel", buf.getvalue(), "sample_review.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

with tab_schema:
    st.write(f"{len(core.FIELD_SPEC)} fields are read from each form. These descriptions go into the model prompt.")
    st.dataframe(pd.DataFrame(core.FIELD_SPEC, columns=["field", "what the model reads"]), use_container_width=True, height=500)

with tab_about:
    st.markdown(
        """
**Real pipeline (private):** photos or scanned PDFs go in, a Qwen3-VL 8B model reads each page on a free Colab T4,
and one Excel row per form comes out with confidence-based flags.

**This demo:** 12 synthetic forms were drawn with random handwriting-style jitter and run through that pipeline once.
The app compares the model output with what was written and applies the same kind of cross-checks (BMI vs height/weight,
BP range, EC number format, missing required fields, unreadable `?` characters).

**Learning loop:** corrected Excel files are compared with the model's original values; repeated misreads become
automatic fixes and common wording is added to the prompt. No names, EC numbers or photos are stored.
"""
    )
