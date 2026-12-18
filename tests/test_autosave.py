
import os, sys, io, json, subprocess, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tests.test_imaging import synth
from tests.test_pipeline import jpg


def test_excel_is_rewritten_while_reading(tmp_path, monkeypatch):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("FORMX_FAKE", "1")
    from formx import notebook as nb, jobs
    folder = tmp_path / "imgs"; folder.mkdir()
    for i, quad in enumerate([[(250, 200), (950, 150), (1020, 1350), (200, 1400)], [(300, 220), (900, 180), (980, 1300), (260, 1350)]]):
        (folder / f"{i}.jpg").write_bytes(jpg(synth(quad)))
    out = tmp_path / "excel"
    job, info = nb.make_job(folder=str(folder), autosave_dir=str(out), autosave_seconds=0)
    root = os.path.join(os.path.dirname(__file__), "..")
    r = subprocess.run([sys.executable, "-m", "formx.worker", job], capture_output=True, text=True, cwd=root, env=dict(os.environ))
    assert r.returncode == 0, r.stderr
    files = [f for f in os.listdir(out) if f.endswith(".xlsx")]
    assert len(files) == 1 and not [f for f in os.listdir(out) if f.startswith(".tmp_")]
    from openpyxl import load_workbook
    ws = load_workbook(out / files[0])["Data"]
    assert ws.max_row == 1 + len(jobs.read_rows(job)) == 3
    assert not os.path.exists(os.path.join(job, "autosave.log"))


def test_autosave_failure_never_stops_reading(tmp_path, monkeypatch):
    from formx import worker
    save = worker.make_autosaver(str(tmp_path), {"autosave_dir": str(tmp_path / "x"), "autosave_seconds": 0})
    save(force=True)
    assert "autosave.log" in os.listdir(tmp_path)
