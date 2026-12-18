
import os, sys, json
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from formx import core, learn
from tests.test_core import SAMPLE, raw, TODAY


def mkjob(tmp_path):
    p = tmp_path / "job"; p.mkdir()
    return str(p)


def test_corrections_apply_and_verify(tmp_path):
    job = mkjob(tmp_path)
    r = raw(dict(SAMPLE, weight_kg="150"), conf={"weight_kg": 0.4})
    assert core.evaluate(r, today=TODAY)["needs_verification"]
    learn.save_correction(job, "000001", {"weight_kg": "105"}, r["values"])
    patched, corr, ver = learn.apply(job, [r])
    assert patched[0]["values"]["weight_kg"] == "105" and patched[0]["verified"]
    assert not core.evaluate(patched[0], today=TODAY)["needs_verification"]
    assert corr[0]["model_value"] == "150" and corr[0]["corrected_value"] == "105"


def test_verified_without_edit_clears_flag(tmp_path):
    job = mkjob(tmp_path)
    r = raw(SAMPLE, conf={"weight_kg": 0.3})
    learn.save_correction(job, "000001", {"weight_kg": "105"}, r["values"])
    patched, corr, ver = learn.apply(job, [r])
    assert corr == [] and not core.evaluate(patched[0], today=TODAY)["needs_verification"]


def test_fixes_need_three_repeats_and_job_counted_once(tmp_path, monkeypatch):
    monkeypatch.setattr(learn, "KNOW_PATH", str(tmp_path / "k.json"))
    job = mkjob(tmp_path)
    raws = []
    for i in range(3):
        r = raw(dict(SAMPLE, cvs="NAO"), image_id=f"{i:06d}")
        raws.append(r)
        learn.save_correction(job, r["image_id"], {"cvs": "NAD"}, r["values"])
    patched, corr, ver = learn.apply(job, raws)
    k = learn.updated_knowledge("j1", patched, corr)
    assert k["fixes"]["cvs"] == {"nao": "NAD"} and k["vocab"]["cvs"]["No Abnormality Detected"] == 3 and k["forms_verified"] == 3
    json.dump(k, open(learn.KNOW_PATH, "w"))
    assert learn.updated_knowledge("j1", patched, corr)["forms_verified"] == 3
    assert "cvs: No Abnormality Detected" in learn.hints()
    r = raw(dict(SAMPLE, cvs="NAO"))
    assert core.evaluate(r, today=TODAY, fixes=k["fixes"])["cvs"] == "No Abnormality Detected"


def test_accuracy_table(tmp_path):
    job = mkjob(tmp_path)
    r = raw(SAMPLE)
    learn.save_correction(job, "000001", {"bp": "150/90"}, r["values"])
    p, c, v = learn.apply(job, [r])
    t = learn.accuracy([r], c, v).set_index("field")
    assert t.loc["bp", "error_rate_%"] == 100.0 and t.loc["cvs", "error_rate_%"] == 0.0
