
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from formx import core
from tests.test_core import SAMPLE, raw, TODAY

NAD = "No Abnormality Detected"


def test_nad_variants():
    for v in ["NAD", "N.AD", "N.A.D.", "N A D", "nad", "- NAD -", "\u2014 NAD \u2014", "N-A-D", "NAD."]:
        assert core.normalize("cvs", v) == NAD, v


def test_nad_inside_text_and_not_inside_words():
    assert core.normalize("remarks", "NAD, DM since 3 months") == NAD + ", DM since 3 months"
    for v in ["NADIA", "BANDAGE", "ANAD", "N/A", "NA", "NO AD", "NAO"]:
        assert core.normalize("remarks", v) == v, v


def test_identifiers_and_numbers_untouched():
    assert core.normalize("name", "NAD") == "NAD" and core.normalize("ec_no", "N.A.D") == "N.A.D"


def test_ecg_n_becomes_normal_but_other_fields_keep_n():
    for v in ["N", "(N)", "N.", "ECG - N", "n"]:
        assert core.normalize("ecg", v) == "Normal", v
    assert core.normalize("ecg", "NAD") == NAD and core.normalize("ecg", "NSR") == "NSR"
    assert core.normalize("cvs", "N") == "N"


def test_sample_row_uses_normalised_values():
    r = core.evaluate(raw(dict(SAMPLE, color_vision="N.AD", ecg="N")), today=TODAY)
    assert r["color_vision"] == NAD and r["ecg"] == "Normal" and r["cvs"] == NAD and not r["needs_verification"]


def test_typing_nad_in_excel_is_not_a_correction():
    from formx import learn
    assert learn.norm_cell("NAD", "cvs") == NAD and learn.norm_cell(" n.a.d ", "gi") == NAD
