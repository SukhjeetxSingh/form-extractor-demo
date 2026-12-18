import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tests.test_pdf import make_pdf
from formx import notebook as nb, jobs


def test_skip_pages(tmp_path, monkeypatch):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    a, b = str(tmp_path / "1(1).pdf"), str(tmp_path / "2.pdf")
    make_pdf(a, [1, 2, 3, 4, 5]); make_pdf(b, [6, 7])
    job, info = nb.make_job([a, b], skip_pages={"1(1).pdf": 3})
    names = [m["orig"] for m in jobs.read_json(os.path.join(job, "manifest.json"))]
    assert names == ["1(1).pdf::p004", "1(1).pdf::p005", "2.pdf::p001", "2.pdf::p002"], names
