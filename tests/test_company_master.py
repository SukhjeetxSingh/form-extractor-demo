import os, sys, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
ROOT = os.path.join(os.path.dirname(__file__), "..")


def test_company_master(tmp_path):
    env = dict(os.environ, FORMX_FAKE="1", WORK_DIR=str(tmp_path / "work"))
    code = r"""
import os, sys
sys.path.insert(0, %r)
from tests.test_imaging import synth
from tests.test_pipeline import jpg
from formx import notebook as nb, checkpoint
import pandas as pd
tmp = %r
pts = [[(250,200),(950,150),(1020,1350),(200,1400)], [(300,220),(900,180),(980,1300),(260,1350)], [(280,210),(930,170),(1000,1330),(230,1380)]]
paths = []
for i, p in enumerate(pts):
    q = os.path.join(tmp, f"p{i}.jpg"); open(q, "wb").write(jpg(synth(p))); paths.append(q)
main = os.path.join(tmp, "drive")
for run, ps, plat in (("run1", paths[:2], "Colab"), ("run2", paths[1:], "Colab"), ("kr1", paths[:1], "Kaggle")):
    store = checkpoint.company_store(main, "ABC: Ltd", run, plat)
    job, _ = nb.make_job(ps, batch_images=2, autosave_dir=os.path.join(tmp, "xl" + run), autosave_seconds=0)
    nb.run(job, poll=1, store=store)
assert os.path.isdir(os.path.join(main, "ABC_ LTD", "Company Extracted Data - Colab", "run1"))
path, n, k = checkpoint.build_master(main, "ABC_ Ltd")
assert (n, k) == (3, 3), (n, k)
assert os.path.basename(path) == "MasterABC_ LTD.xlsx" and len(pd.read_excel(path, sheet_name=0)) >= 3
print("OK")
""" % (ROOT, str(tmp_path))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=ROOT, timeout=170)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout + r.stderr
