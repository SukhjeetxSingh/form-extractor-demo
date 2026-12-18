import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest
from formx import checkpoint as ck


def mk(tmp_path, name, data=b"x"):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


def test_company_and_run(tmp_path):
    a, b = mk(tmp_path, "abc_batch1.pdf"), mk(tmp_path, "ABC_batch2.pdf", b"yy")
    assert ck.company_from_files([a, b]) == "ABC"
    r1 = ck.run_name_from_files([a, b])
    assert r1 == ck.run_name_from_files([b, a]) and r1.startswith("batch1+batch2-")
    mk(tmp_path, "ABC_batch2.pdf", b"changed")
    assert ck.run_name_from_files([a, b]) != r1


def test_errors(tmp_path):
    with pytest.raises(ValueError):
        ck.company_from_files([mk(tmp_path, "2.pdf")])
    with pytest.raises(ValueError):
        ck.company_from_files([mk(tmp_path, "ABC_1.pdf"), mk(tmp_path, "XYZ_1.pdf")])


def test_no_double_underscore(tmp_path):
    a = mk(tmp_path, "ABC__x__y.pdf")
    assert "__" not in ck.run_name_from_files([a])
    assert ck.company_from_files([a]) == "ABC"
