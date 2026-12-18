
import json, sys, os
from datetime import date
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from formx import core as C

SAMPLE = {"sr_no": "1", "name": "TEST PERSON", "ec_no": "20000001", "exam_date": "15/12/2026", "dob": "20.08.1988",
          "age": "38", "sex": "M", "date_of_joining": "01.11.2013", "personal_history": "K/H/O DM since 3 months",
          "addiction": "left addiction since 2 yrs", "diet": "mix", "height_cm": "173", "weight_kg": "105",
          "bp": "160/100", "pulse": "84", "spo2": "98", "bmi": "35", "far_R_noglass": "6/6", "far_L_noglass": "6/6",
          "near_R_noglass": "N6", "near_L_noglass": "N6", "color_vision": "NAD", "cvs": "NAD", "ecg": "N",
          "respiratory": "NAD", "gi": "NAD", "cns": "NAD", "skeletal": "NAD", "skin_genitals": "NAD",
          "remarks": "K/C/O DM taking RX from PVT"}
TODAY = date(2026, 12, 15)


def raw(values, **kw):
    d = {"image_id": "000001", "source_file": "a.jpg", "status": "ok", "values": values, "conf": {}, "page_ok": True}
    d.update(kw)
    return d


def test_clean_sample_not_flagged():
    r = C.evaluate(raw(SAMPLE), today=TODAY)
    assert r["needs_verification"] is False, r["flag_reason"]


def test_bmi_mismatch_flagged():
    r = C.evaluate(raw(dict(SAMPLE, weight_kg="150")), today=TODAY)
    assert r["needs_verification"] and "BMI mismatch" in r["flag_reason"] and "bmi" in r["flag_fields"]


def test_age_vs_dob():
    assert "age" in C.evaluate(raw(dict(SAMPLE, age="40")), today=TODAY)["flag_fields"]


def test_missing_and_question_mark():
    r = C.evaluate(raw(dict(SAMPLE, sr_no=None, bp="1?0/100")), today=TODAY)
    assert "sr_no" in r["flag_fields"] and "bp" in r["flag_fields"]


def test_bad_bp_and_blank_dash():
    r = C.evaluate(raw(dict(SAMPLE, bp="100/160", teeth="-")), today=TODAY)
    assert "bp" in r["flag_fields"] and r["teeth"] is None


def test_low_conf_threshold_is_live():
    conf = {"weight_kg": 0.5}
    assert C.evaluate(raw(SAMPLE, conf=conf), thr=0.85, today=TODAY)["needs_verification"]
    assert not C.evaluate(raw(SAMPLE, conf=conf), thr=0.4, today=TODAY)["needs_verification"]


def test_default_exam_date_and_skip():
    v = dict(SAMPLE, exam_date=None, name=None, dob=None, age=None, sex=None)
    r = C.evaluate(raw(v), default_exam_date="15/12/2026", skip=("name", "dob", "age", "sex"), today=TODAY)
    assert r["needs_verification"] is False, r["flag_reason"]


def test_parse_tolerates_broken_json():
    text = 'Sure! {"sr_no": "12", "name": "A \\"B\\"", "bp": "120/80", "page_ok": true, "ecg": null, "cvs": "NAD'
    p = C.parse_output(text)
    assert p["sr_no"][0] == "12" and p["name"][0] == 'A "B"' and p["page_ok"][0] is True and p["ecg"][0] is None
    assert "cvs" not in p


def test_confidence_mapping():
    text = '{"sr_no": "12", "bp": "120/80"}'
    p = C.parse_output(text)
    ends, probs, pos = [], [], 0
    pieces = ['{"', 'sr_no', '": "', '12', '", "', 'bp', '": "', '120', '/', '80', '"}']
    pr = [1, 1, 1, 0.99, 1, 1, 1, 0.97, 0.4, 0.9, 1]
    for pc, q in zip(pieces, pr):
        pos += len(pc); ends.append(pos); probs.append(q)
    assert pos == len(text)
    c = C.field_confidences(p, ends, probs)
    assert c["sr_no"] == 0.99 and c["bp"] == 0.4


def test_dataframe_duplicates_missing_and_excel():
    raws = []
    for i, sr in enumerate(["1", "2", "2", "5", None]):
        raws.append(raw(dict(SAMPLE, sr_no=sr, ec_no=str(20000000 + i)), image_id=f"{i:06d}", source_file=f"{i}.jpg"))
    raws.append(raw({}, image_id="000009", source_file="bad.jpg", status="error", error="cannot open"))
    raws.append(raw(dict(SAMPLE, sr_no="9", remarks="=SUM(A1)\x07"), image_id="000010", source_file="f.jpg"))
    df, s = C.build_dataframe(raws, 0.85)
    assert s["missing_sr"] == [3, 4, 6, 7, 8] and s["dup_sr"] == [2]
    assert df["sr_no"].iloc[0] == 1 and df["sr_no"].isna().tail(2).all()
    data = C.to_excel(df, s, {"x": 1})
    from openpyxl import load_workbook
    import io
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["Data", "Flagged only", "Summary", "_original"]
    assert wb["_original"].sheet_state == "hidden"
    ws = wb["Data"]
    assert ws["A1"].value == "sr_no" and ws["A2"].value == 1
    rem = [c.value for row in ws.iter_rows(min_row=2) for c in row if c.value and str(c.value).startswith("=SUM")]
    assert rem and ws.cell(row=1, column=1).fill.fgColor.rgb.endswith("D9E1F2")
