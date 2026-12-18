import os, sys, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
ROOT = os.path.join(os.path.dirname(__file__), "..")


def test_checkpoint_resume(tmp_path):
    env = dict(os.environ, FORMX_FAKE="1", WORK_DIR=str(tmp_path / "work"))
    code = r"""
import os, sys, json
sys.path.insert(0, %r)
from tests.test_imaging import synth
from tests.test_pipeline import jpg
from formx import notebook as nb, jobs, checkpoint
tmp = %r
pts = [[(250,200),(950,150),(1020,1350),(200,1400)], [(300,220),(900,180),(980,1300),(260,1350)], [(280,210),(930,170),(1000,1330),(230,1380)]]
paths = []
for i, p in enumerate(pts):
    q = os.path.join(tmp, f"p{i}.jpg"); open(q, "wb").write(jpg(synth(p))); paths.append(q)
store = checkpoint.DirStore(os.path.join(tmp, "drive"))
job, _ = nb.make_job(paths, batch_images=2, autosave_dir=os.path.join(tmp, "xl"), autosave_seconds=0)
assert nb.run(job, poll=1, store=store)["done"] == 3
assert os.path.exists(os.path.join(tmp, "drive", "rows.jsonl")) and os.path.exists(os.path.join(tmp, "drive", "latest.xlsx"))
lines = open(os.path.join(tmp, "drive", "rows.jsonl")).read().splitlines()
open(os.path.join(tmp, "drive", "rows.jsonl"), "w").write("\n".join(lines[:2]) + "\n")
job2, _ = nb.make_job(paths, batch_images=2)
assert checkpoint.restore(job2, store) == 2
assert len(jobs.done_ids(job2)) == 2
p = nb.run(job2, poll=1, store=store)
assert p["state"] == "done" and p["done"] == 3, p
assert len(open(os.path.join(tmp, "drive", "rows.jsonl")).read().splitlines()) == 3
print("OK")
""" % (ROOT, str(tmp_path))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=ROOT, timeout=170)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout + r.stderr
