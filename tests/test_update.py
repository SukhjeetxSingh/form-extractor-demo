
import os, sys, json
from datetime import date
import pandas as pd
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from formx import core as C, master as M, notebook as nb, jobs, worker, calibrate
from formx.fake_engine import FakeEngine
from tests.test_core import SAMPLE, raw, TODAY


def test_prompt_has_new_rules_and_no_circle_requirement():
    assert "Layout rules" in C.PROMPT and "NEVER copy the Without Glass value" in C.PROMPT
    assert "TOP-RIGHT" in C.PROMPT and "usually NOT circled" in C.PROMPT


def test_evaluate_applies_post_fixes():
    v = dict(SAMPLE, cvs=None, gi=None, cns="NAD", diet="Wg", far_R_glass="6/6", far_R_noglass="6/6")
    r = C.evaluate(raw(v), today=TODAY)
    assert r["gi"] == C.NAD_TEXT and r["diet"] == "Veg"
    assert "far_R_glass" in r["flag_fields"] and "diet" in r["flag_fields"]


def test_ec_must_have_8_digits():
    assert "ec_no" in C.evaluate(raw(dict(SAMPLE, ec_no="2000078")), today=TODAY)["flag_fields"]
    assert "ec_no" in C.evaluate(raw(dict(SAMPLE, ec_no="200000201")), today=TODAY)["flag_fields"]
    assert "ec_no" not in C.evaluate(raw(SAMPLE), today=TODAY)["flag_fields"]


def test_batch_exam_date_outlier_flagged():
    raws = [raw(dict(SAMPLE, sr_no=str(i), ec_no=str(20000000 + i)), image_id=f"{i:06d}", source_file=f"{i}.jpg") for i in range(1, 5)]
    raws.append(raw(dict(SAMPLE, sr_no="9", ec_no="20000009", exam_date="16/01/2023"), image_id="000009", source_file="9.jpg"))
    df, _ = C.build_dataframe(raws, 0.85)
    bad = df[df["exam_date"] == "16/01/2023"].iloc[0]
    assert "usual date 15/12/2026" in bad["flag_reason"] and "exam_date" in bad["flag_fields"]
    assert not df[df["exam_date"] == "15/12/2026"]["flag_reason"].str.contains("usual date").any()


def staff_file(path):
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active
    ws.append(["Staff list"]); ws.append([])
    ws.append(["Sr", "Emp. Code", "Employee Name", "D.O.J."])
    ws.append([1, 20000001, "TEST PERSON", "01/11/2013"])
    ws.append([2, 20000002, "DHARMESH B. PADARIYA", "01/08/2009"])
    wb.save(path)


def test_master_detects_and_corrects(tmp_path):
    p = str(tmp_path / "staff.xlsx"); staff_file(p)
    m = M.load_master(p)
    assert list(m["ec"]) == ["20000001", "20000002"] and m.loc[1, "doj"] == "01/08/2009"
    raws = [raw(dict(SAMPLE, name="TEST PERSN", date_of_joining="01/11/2012", ec_no="20000001"),
                image_id="000001", source_file="a.jpg", conf={"name": 0.3}),
            raw(dict(SAMPLE, sr_no="2", ec_no="2000002", name="DHARMESH B PADARIYA"), image_id="000002", source_file="b.jpg"),
            raw(dict(SAMPLE, sr_no="3", ec_no="20000077", name="NOBODY HERE"), image_id="000003", source_file="c.jpg")]
    df, _ = C.build_dataframe(raws, 0.85)
    out = M.apply_master(df, m).set_index("image_id")
    a, b, c = out.loc["000001"], out.loc["000002"], out.loc["000003"]
    assert a["name"] == "TEST PERSON" and a["date_of_joining"] == "01/11/2013" and "name" not in str(a["flag_fields"]).split(",")
    assert b["ec_no"] == "20000002" and "corrected" in b["master_note"]
    assert c["needs_verification"] and "not in master" in c["flag_reason"]


def make_job(tmp_path):
    job = str(tmp_path / "job"); os.makedirs(job)
    jobs.write_json(os.path.join(job, "config.json"), {"model": "x", "mask_enabled": False})
    jobs.append_row(job, {"image_id": "000001", "source_file": "a.jpg", "status": "ok", "values": dict(SAMPLE, name="TEST PERSN", diet="Wg"),
                          "conf": {"name": 0.3, "diet": 0.5}, "page_ok": True})
    jobs.append_row(job, {"image_id": "000002", "source_file": "b.jpg", "status": "error", "error": "GPU out of memory", "values": {}, "conf": {}})
    return job


def test_save_excel_with_master_and_raw_sheets(tmp_path):
    from openpyxl import load_workbook
    p = str(tmp_path / "staff.xlsx"); staff_file(p)
    job = make_job(tmp_path)
    path, df, _ = nb.save_excel(job, str(tmp_path / "out"), 0.85, None, master=M.load_master(p))
    wb = load_workbook(path)
    assert wb.sheetnames == ["Data", "Model raw", "Confidence", "Flagged only", "Summary", "_original"]
    raw_ws = wb["Model raw"]
    heads = [c.value for c in raw_ws[1]]
    row = {h: raw_ws.cell(2, i + 1).value for i, h in enumerate(heads)}
    assert row["name"] == "TEST PERSN" and row["diet"] == "Wg"
    data = wb["Data"]; dh = [c.value for c in data[1]]
    d1 = {h: data.cell(2, i + 1).value for i, h in enumerate(dh)}
    assert d1["name"] == "TEST PERSON" and d1["diet"] == "Veg"


def test_corrected_excel_can_still_be_learned_from(tmp_path):
    from formx import learn
    p = str(tmp_path / "staff.xlsx"); staff_file(p)
    job = make_job(tmp_path)
    path, _, _ = nb.save_excel(job, str(tmp_path / "out"), 0.85, None, master=M.load_master(p))
    res = learn.import_corrected(open(path, "rb").read(), True)
    assert res["raws"]


def test_retry_errors_removes_only_error_rows(tmp_path):
    job = make_job(tmp_path)
    assert nb.retry_errors(job) == 1
    assert [r["image_id"] for r in jobs.read_rows(job)] == ["000001"]


def test_serial_number_reread_from_top_right_strip():
    page = Image.new("RGB", (1000, 1414), "white")
    digits, conf = worker.reread_sr(FakeEngine(), page, {})
    assert digits == "42" and conf == 0.98
    r = {"values": {"sr_no": None}, "conf": {"sr_no": None}, "notes": []}
    assert worker.apply_sr_reread(FakeEngine(), r, page, {"sr_reread": "auto"})["values"]["sr_no"] == "42"
    r = {"values": {"sr_no": "7"}, "conf": {"sr_no": 0.99}, "notes": []}
    assert worker.apply_sr_reread(FakeEngine(), r, page, {"sr_reread": "auto"})["values"]["sr_no"] == "7"
    r = {"values": {"sr_no": "7"}, "conf": {"sr_no": 0.99}, "notes": []}
    out = worker.apply_sr_reread(FakeEngine(), r, page, {"sr_reread": "always"})
    assert out["values"]["sr_no"] == "42" and out["notes"]
    r = {"values": {"sr_no": None}, "conf": {}, "notes": []}
    assert worker.apply_sr_reread(FakeEngine(), r, page, {"sr_reread": "off"})["values"]["sr_no"] is None
