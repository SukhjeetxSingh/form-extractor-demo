import io
import os
import sys
import random

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pandas as pd
import streamlit as st
from openpyxl.styles import PatternFill

from formx import core
from synth import make_form

st.set_page_config(page_title="Medical Form Extractor - Demo", layout="wide")
st.title("Medical form extractor - demo")
st.warning(
    "DEMO MODE: every form below is a synthetic, computer-drawn imitation of messy handwriting with fictional "
    "people. No vision model runs in this public app and it accepts no uploads. The real pipeline (Qwen3-VL 8B on a "
    "Colab GPU) is run privately on authorised records. Values shown are the data each sample form was drawn from."
)

FIRST = ["Rahul", "Anita", "Suresh", "Meena", "Imran", "Kavita", "Deepak", "Farida", "Mahesh", "Pooja", "Vikram", "Sunita"]
LAST = ["Verma", "Patel", "Nair", "Sharma", "Khan", "Joshi", "Singh", "Desai", "Rao", "Mehta", "Gupta", "Iyer"]
NOTES = ["NAD", "N.A.D", "N A D", "Wt high", "advised diet", "BP high - review", "Fit", "K/C/O DM", "-"]


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


@st.cache_data
def build_samples(n=12, seed=11):
    rnd = random.Random(seed)
    rows = []
    for i in range(n):
        h = rnd.randint(150, 182)
        w = rnd.randint(52, 108)
        sex = rnd.choice(["M", "F"])
        name = f"{rnd.choice(FIRST)} {rnd.choice(LAST)}"
        v = {
            "sr_no": str(i + 1), "name": name, "ec_no": f"2000{rnd.randint(100, 9999):04d}",
            "exam_date": "15/12/2026", "dob": f"{rnd.randint(1, 28):02d}.{rnd.randint(1, 12):02d}.{rnd.randint(1965, 1999)}",
            "age": str(rnd.randint(27, 60)), "sex": sex, "height_cm": str(h), "weight_kg": str(w),
            "bp": f"{rnd.randint(104, 162)}/{rnd.randint(68, 102)}", "pulse": str(rnd.randint(62, 96)),
            "spo2": str(rnd.randint(96, 99)), "bmi": str(round(w / (h / 100) ** 2)),
            "cvs": rnd.choice(["NAD", "N.A.D", "N A D"]), "ecg": rnd.choice(["N", "Normal"]),
            "respiratory": "NAD", "remarks": rnd.choice(NOTES), "signature_present": True,
        }
        if i % 5 == 2:
            v["weight_kg"] = str(w + 41)
        if i % 6 == 4:
            v["pulse"] = ""
        if i == 8:
            v["name"] = "Su?il Rao"
        if i == 10:
            v["bp"] = "1?0/90"
        rows.append(v)
    return rows


@st.cache_data
def form_png(i):
    buf = io.BytesIO()
    make_form(build_samples()[i], seed=100 + i).save(buf, "PNG")
    return buf.getvalue()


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


def to_excel(df, flags):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        df.to_excel(xw, sheet_name="Data", index=False)
        ws = xw.sheets["Data"]
        light, dark = PatternFill("solid", fgColor="FFC7CE"), PatternFill("solid", fgColor="FF7C80")
        cols = list(df.columns)
        for i, cells in enumerate(flags):
            if cells:
                for j in range(1, len(cols) + 1):
                    ws.cell(row=i + 2, column=j).fill = light
                for k in cells:
                    if k in cols:
                        ws.cell(row=i + 2, column=cols.index(k) + 1).fill = dark
    return buf.getvalue()


samples = build_samples()
cols = [c for c in core.FIELDS if any(c in s for s in samples)]
df = pd.DataFrame([{c: s.get(c) for c in cols} for s in samples])
results = [check(s) for s in samples]
df["flag_reason"] = [r[0] for r in results]
flags = [r[1] for r in results]

tab_demo, tab_all, tab_schema, tab_about = st.tabs(["Input vs output", "All forms", "Field schema", "How it works"])

with tab_demo:
    i = st.selectbox("Choose a sample form", range(len(samples)),
                     format_func=lambda k: f"Form {k + 1}" + ("  (flagged)" if flags[k] else ""))
    left, right = st.columns([3, 2])
    with left:
        st.subheader("Input: messy handwritten form")
        st.image(form_png(i), use_container_width=True)
        st.download_button("Download this sample form (PNG)", form_png(i), f"sample_form_{i + 1}.png", "image/png")
    with right:
        st.subheader("Output: extracted row")
        rec = {c: samples[i].get(c) for c in cols}
        out = pd.DataFrame({"field": list(rec), "value": [("" if v is None else str(v)) for v in rec.values()]})
        bad = flags[i]
        st.dataframe(out.style.apply(lambda r: ["background-color: #ff7c80" if r["field"] in bad else ""] * 2, axis=1),
                     use_container_width=True, height=520, hide_index=True)
        if results[i][0]:
            st.error("Flagged for human check: " + results[i][0])
        else:
            st.success("No flags raised: row is likely correct (still spot-check a sample).")

with tab_all:
    def style(row):
        cells = flags[row.name]
        return ["background-color: #ff7c80" if c in cells else ("background-color: #ffc7ce" if cells else "") for c in df.columns]
    c1, c2 = st.columns(2)
    c1.metric("Forms read", len(df))
    c2.metric("Flagged for human check", sum(1 for f in flags if f))
    st.dataframe(df.style.apply(style, axis=1), use_container_width=True, height=420)
    st.caption("Light red = row needs a human check. Darker red = the cells that caused the flag.")
    st.download_button("Download sample Excel", to_excel(df, flags), "sample_review.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

with tab_schema:
    st.write(f"{len(core.FIELD_SPEC)} fields are read from each form. These descriptions go into the model prompt.")
    st.dataframe(pd.DataFrame(core.FIELD_SPEC, columns=["field", "what the model reads"]), use_container_width=True, height=500)

with tab_about:
    st.markdown(
        """
**Real pipeline (private):** photos or scanned PDFs go in, a Qwen3-VL 8B model reads each page on a free Colab T4,
and one Excel row per form comes out with confidence-based flags.

**What this demo shows:** a synthetic handwritten-style input next to the structured output, the review colouring and
cross-checks (BMI vs height/weight, BP range, EC number format, missing required fields, unreadable `?` characters),
and the Excel export.

**Learning loop:** corrected Excel files are compared with the model's original values; repeated misreads become
automatic fixes and common wording is added to the prompt. No names, EC numbers or photos are stored.
"""
    )
