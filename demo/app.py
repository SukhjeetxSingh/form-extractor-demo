import io
import os
import sys
import json
import itertools

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
import streamlit as st
from openpyxl.styles import PatternFill

from formx import core, fake_engine

st.set_page_config(page_title="Medical Form Extractor - Demo", layout="wide")
st.title("Medical form extractor - demo")
st.warning(
    "DEMO MODE: this public app runs on synthetic sample data only. No vision model runs here and nothing you "
    "do uploads a real form. The real pipeline (Qwen3-VL on a Colab GPU) is run privately on authorised records."
)

tab_demo, tab_schema, tab_about = st.tabs(["Review demo", "Field schema", "How it works"])


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def generate(n):
    fake_engine._counter = itertools.count(1)
    raws = fake_engine.FakeEngine().read([None] * n)
    return pd.DataFrame([json.loads(r["text"]) for r in raws])


def check(row):
    reasons, cells = [], set()
    for k in core.REQUIRED:
        if not row.get(k):
            reasons.append(f"missing {k}")
            cells.add(k)
    h, w, b = num(row.get("height_cm")), num(row.get("weight_kg")), num(row.get("bmi"))
    if h and w and b:
        calc = w / ((h / 100) ** 2)
        if abs(calc - b) > 1.5:
            reasons.append(f"BMI {b:g} does not match weight/height ({calc:.1f})")
            cells |= {"bmi", "weight_kg", "height_cm"}
    try:
        sys_, dia = (int(x) for x in str(row.get("bp")).split("/"))
        if not (70 <= sys_ <= 250 and 40 <= dia <= 150):
            raise ValueError
    except ValueError:
        reasons.append("BP format or range")
        cells.add("bp")
    ec = str(row.get("ec_no") or "")
    if core.EC_DIGITS and not (ec.isdigit() and len(ec) == core.EC_DIGITS):
        reasons.append(f"EC no should be {core.EC_DIGITS} digits")
        cells.add("ec_no")
    return "; ".join(reasons), cells


def to_excel(df, flags):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        df.to_excel(xw, sheet_name="Data", index=False)
        ws = xw.sheets["Data"]
        light, dark = PatternFill("solid", fgColor="FFC7CE"), PatternFill("solid", fgColor="FF7C80")
        cols = list(df.columns)
        for i, cells in enumerate(flags):
            if not cells:
                continue
            for j in range(1, len(cols) + 1):
                ws.cell(row=i + 2, column=j).fill = light
            for k in cells:
                if k in cols:
                    ws.cell(row=i + 2, column=cols.index(k) + 1).fill = dark
    return buf.getvalue()


with tab_demo:
    n = st.slider("Number of synthetic forms", 5, 50, 14)
    raw = generate(n)
    cols = [c for c in core.FIELDS if c in raw.columns]
    df = raw[cols].copy()
    results = [check(r) for r in df.to_dict("records")]
    df["flag_reason"] = [r[0] for r in results]
    flags = [r[1] for r in results]

    c1, c2, c3 = st.columns(3)
    c1.metric("Forms read", len(df))
    c2.metric("Flagged for human check", sum(1 for f in flags if f))
    c3.metric("Clean rows", sum(1 for f in flags if not f))

    def style(row):
        cells = flags[row.name]
        out = []
        for c in df.columns:
            if c in cells:
                out.append("background-color: #ff7c80")
            elif cells:
                out.append("background-color: #ffc7ce")
            else:
                out.append("")
        return out

    st.dataframe(df.style.apply(style, axis=1), use_container_width=True, height=420)
    st.caption("Light red = row needs a human check. Darker red = the cells that caused the flag. "
               "Every value above is generated sample data.")
    st.download_button("Download sample Excel", to_excel(df, flags), "sample_review.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

with tab_schema:
    st.write(f"{len(core.FIELD_SPEC)} fields are read from each form. These descriptions go into the model prompt.")
    st.dataframe(pd.DataFrame(core.FIELD_SPEC, columns=["field", "what the model reads"]),
                 use_container_width=True, height=500)

with tab_about:
    st.markdown(
        """
**Real pipeline (private):** photos or scanned PDFs go in, a Qwen3-VL 8B model reads each page on a free Colab T4,
and one Excel row per form comes out with confidence-based flags.

**What this demo shows:** the field schema, the review colouring and cross-checks (BMI vs height/weight, BP range,
EC number format, missing required fields), and the Excel export.

**Learning loop:** corrected Excel files are compared with the model's original values; repeated misreads become
automatic fixes and common wording is added to the prompt. No names, EC numbers or photos are stored.
"""
    )
