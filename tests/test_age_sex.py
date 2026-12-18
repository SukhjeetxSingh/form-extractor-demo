
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from formx import core
from tests.test_core import SAMPLE, raw, TODAY


def test_sex_and_age_normalised():
    assert [core.normalize("sex", x) for x in ["M", "male", "f.", "Female"]] == ["M", "M", "F", "F"]
    assert core.normalize("age", "38 yrs") == "38" and core.normalize("age", "3B") == "3B"


def test_sample_has_separate_columns_and_is_clean():
    r = core.evaluate(raw(SAMPLE), today=TODAY)
    assert r["age"] == "38" and r["sex"] == "M" and "age_sex" not in r and not r["needs_verification"]


def test_bad_sex_and_age_flagged():
    assert "sex" in core.evaluate(raw(dict(SAMPLE, sex="X")), today=TODAY)["flag_fields"]
    assert "age" in core.evaluate(raw(dict(SAMPLE, age="3B")), today=TODAY)["flag_fields"]


def test_old_combined_results_still_load():
    v = {k: x for k, x in SAMPLE.items() if k not in ("age", "sex")}
    v["age_sex"] = "38/M"
    r = core.evaluate(raw(v), today=TODAY)
    assert r["age"] == "38" and r["sex"] == "M" and not r["needs_verification"]
