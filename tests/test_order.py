
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image
from formx import jobs, core as C, notebook as nb
from tests.test_core import SAMPLE, raw


def _imgs(folder, names):
    for i, n in enumerate(names):
        Image.new("RGB", (200 + i * 7, 300), (i * 20 % 255, 90, 160)).save(folder / n)


def test_natural_and_explicit_file_order(tmp_path, monkeypatch):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "w"))
    d = tmp_path / "in"; d.mkdir()
    _imgs(d, ["10.jpg", "2.jpg", "1(1).jpg", "3.jpg"])
    job, _ = nb.make_job(folder=str(d))
    assert [m["orig"] for m in jobs.read_json(os.path.join(job, "manifest.json"), [])] == ["1(1).jpg", "2.jpg", "3.jpg", "10.jpg"]
    job, _ = nb.make_job(folder=str(d), file_order=["3.jpg", "1(1).jpg"])
    assert [m["orig"] for m in jobs.read_json(os.path.join(job, "manifest.json"), [])] == ["3.jpg", "1(1).jpg", "2.jpg", "10.jpg"]


def test_excel_rows_follow_reading_order_not_serial_number():
    raws = [raw(dict(SAMPLE, sr_no=str(s), ec_no=str(20000000 + i)), image_id=f"{i + 1:06d}", source_file=f"f.pdf::p{i + 1:03d}")
            for i, s in enumerate([30, 5, 17])]
    by_source, _ = C.build_dataframe(raws, 0.85, sort_by="source")
    assert list(by_source["source_file"]) == ["f.pdf::p001", "f.pdf::p002", "f.pdf::p003"]
    by_serial, _ = C.build_dataframe(raws, 0.85)
    assert list(by_serial["sr_no"]) == [5, 17, 30]
