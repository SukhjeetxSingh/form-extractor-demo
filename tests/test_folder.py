
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import subprocess

def test_folder_with_subfolders(tmp_path):
    root = os.path.join(os.path.dirname(__file__), "..")
    code = r"""
import os, sys
sys.path.insert(0, %r)
from tests.test_imaging import synth
from tests.test_pipeline import jpg
from formx import notebook as nb
tmp = %r
os.makedirs(os.path.join(tmp, "photos", "day1"))
open(os.path.join(tmp, "photos", "a.jpg"), "wb").write(jpg(synth([(250,200),(950,150),(1020,1350),(200,1400)])))
open(os.path.join(tmp, "photos", "day1", "b.jpg"), "wb").write(jpg(synth([(300,220),(900,180),(980,1300),(260,1350)])))
open(os.path.join(tmp, "photos", "notes.txt"), "w").write("x")
job, info = nb.make_job([], os.path.join(tmp, "photos"))
assert info["total"] == 2 and len(info["ignored"]) == 1, info
print("OK")
""" % (root, str(tmp_path))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=root,
                       env=dict(os.environ, FORMX_FAKE="1", WORK_DIR=str(tmp_path / "w")))
    assert "OK" in r.stdout, r.stdout + r.stderr
