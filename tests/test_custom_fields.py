
import os, sys, json, subprocess, io

ROOT = os.path.join(os.path.dirname(__file__), "..")


def run(code, fields):
    path = os.path.join(ROOT, ".tmp_fields.json")
    with open(path, "w") as f:
        json.dump(fields, f)
    try:
        env = dict(os.environ, FORMX_CUSTOM_FIELDS=path)
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
    finally:
        os.remove(path)
    assert r.returncode == 0, r.stderr
    return r.stdout


CODE = r"""
import io, json
from formx import core, learn
from tests.test_core import SAMPLE, raw, TODAY
assert '"lab_hba1c"' in core.PROMPT and '"fitness_status"' not in core.PROMPT
assert core.FIELDS[-3:] == ["lab_hba1c", "signature_name", "fitness_status"] and "fitness_status" in core.MANUAL_FIELDS
r = core.evaluate(raw(dict(SAMPLE, lab_hba1c="55")), today=TODAY)
assert "lab_hba1c" in r["flag_fields"], r
assert "lab_hba1c" not in core.evaluate(raw(dict(SAMPLE, lab_hba1c="7.1")), today=TODAY)["flag_fields"]
assert core.parse_output('{"lab_hba1c": "7", "fitness_status": "Fit"}').keys() == {"lab_hba1c"}
df, s = core.build_dataframe([raw(dict(SAMPLE, lab_hba1c="7"))])
assert "fitness_status" in df.columns
data = core.to_excel(df, s, {"job": "J"})
from openpyxl import load_workbook
wb = load_workbook(io.BytesIO(data)); ws = wb["Data"]; head = [c.value for c in ws[1]]
ws.cell(2, head.index("fitness_status") + 1, "Fit"); ws.cell(2, head.index("lab_hba1c") + 1, "7.5")
b = io.BytesIO(); wb.save(b)
res = learn.import_corrected(b.getvalue())
assert [(c["field"], c["corrected_value"]) for c in res["corrections"]] == [("lab_hba1c", "7.5")], res["corrections"]
assert res["raws"][0]["values"]["fitness_status"] == "Fit"
print("OK")
"""


def test_custom_columns_end_to_end():
    out = run(CODE, [
        {"key": "lab_hba1c", "description": "HbA1c", "kind": "read", "min": 3, "max": 20},
        {"key": "signature_name", "description": "Doctor name", "free_text": True},
        {"key": "fitness_status", "kind": "manual"},
        {"key": "bp", "description": "clashes with built-in, must be ignored"},
        {"key": "bad key!", "description": "invalid, ignored"}])
    assert out.strip().endswith("OK")


def test_old_export_without_new_column_is_not_counted_as_error():
    code = r"""
import io
from formx import core, learn
from tests.test_core import SAMPLE, raw
df, s = core.build_dataframe([raw(SAMPLE)])
data = core.to_excel(df, s, {"job": "J"})
print("OK")
"""
    assert run(code, []).strip().endswith("OK")
    # export WITHOUT custom field, import WITH it
    from openpyxl import load_workbook
    sys.path.insert(0, ROOT)
    from formx import core
    from tests.test_core import SAMPLE, raw
    df, s = core.build_dataframe([raw(SAMPLE)])
    data = core.to_excel(df, s, {"job": "J"})
    wb = load_workbook(io.BytesIO(data)); ws = wb["Data"]
    ws.cell(1, ws.max_column + 1, "lab_hba1c"); ws.cell(2, ws.max_column, "7")
    b = io.BytesIO(); wb.save(b)
    path = os.path.join(ROOT, ".tmp_xlsx.xlsx"); open(path, "wb").write(b.getvalue())
    try:
        out = run("from formx import learn\nr = learn.import_corrected(open(%r,'rb').read())\nprint(len(r['corrections']))" % path,
                  [{"key": "lab_hba1c", "description": "HbA1c"}])
    finally:
        os.remove(path)
    assert out.strip() == "0"
