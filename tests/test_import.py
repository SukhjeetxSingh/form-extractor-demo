
import io, os, sys
from datetime import datetime
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest
from openpyxl import load_workbook
from formx import core, learn
from tests.test_core import SAMPLE, raw


def make_xlsx():
    raws = [raw(dict(SAMPLE, sr_no="1", weight_kg="150", cvs="NAO", ec_no="20000001"), image_id="000001", source_file="a.jpg"),
            raw(dict(SAMPLE, sr_no="2", ec_no="20000002"), image_id="000002", source_file="b.jpg"),
            raw(dict(SAMPLE, sr_no="3", ec_no="20000003"), image_id="000003", source_file="c.jpg")]
    df, s = core.build_dataframe(raws)
    return core.to_excel(df, s, {"job": "J1"})


def edit(data, changes, delete_image_id=None):
    wb = load_workbook(io.BytesIO(data))
    ws = wb["Data"]
    head = [c.value for c in ws[1]]
    for row in ws.iter_rows(min_row=2):
        iid = row[head.index("image_id")].value
        for field, val in changes.get(iid, {}).items():
            row[head.index(field)].value = val
        if iid == delete_image_id:
            ws.delete_rows(row[0].row)
            break
    out = io.BytesIO(); wb.save(out)
    return out.getvalue()


def test_only_real_changes_become_corrections():
    data = make_xlsx()
    edited = edit(data, {"000001": {"weight_kg": 105, "cvs": "NAD"},
                         "000002": {"exam_date": datetime(2026, 12, 15), "pulse": 84.0}})
    res = learn.import_corrected(edited)
    got = {(c["image_id"], c["field"]): (c["model_value"], c["corrected_value"]) for c in res["corrections"]}
    assert got == {("000001", "weight_kg"): ("150", "105"), ("000001", "cvs"): ("NAO", "No Abnormality Detected")}
    assert res["job"] == "J1" and res["stats"]["rows_changed"] == 1 and res["stats"]["rows_exported"] == 3
    assert all(r["verified"] for r in res["raws"])


def test_row_order_and_deleted_rows():
    data = make_xlsx()
    edited = edit(data, {}, delete_image_id="000002")
    res = learn.import_corrected(edited)
    assert res["stats"]["rows_deleted"] == 1 and len(res["raws"]) == 2 and res["corrections"] == []


def test_verified_only_flagged_or_changed_when_unchecked():
    data = make_xlsx()
    res = learn.import_corrected(data, mark_all_verified=False)
    v = {r["image_id"]: r["verified"] for r in res["raws"]}
    assert v == {"000001": True, "000002": False, "000003": False}


def test_rejects_foreign_workbook():
    from openpyxl import Workbook
    wb = Workbook(); b = io.BytesIO(); wb.save(b)
    with pytest.raises(ValueError):
        learn.import_corrected(b.getvalue())
