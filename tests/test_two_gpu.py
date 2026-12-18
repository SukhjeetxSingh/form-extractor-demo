import os, sys, stat, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
ROOT = os.path.join(os.path.dirname(__file__), "..")


def test_two_gpu_readers(tmp_path):
    stub = tmp_path / "bin"
    stub.mkdir()
    f = stub / "nvidia-smi"
    f.write_text("#!/bin/sh\necho 'GPU 0: Tesla T4 (UUID: a)'\necho 'GPU 1: Tesla T4 (UUID: b)'\n")
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, FORMX_FAKE="1", WORK_DIR=str(tmp_path / "work"), PATH=str(stub) + os.pathsep + os.environ["PATH"])
    code = r"""
import os, sys
sys.path.insert(0, %r)
from tests.test_imaging import synth
from tests.test_pipeline import jpg
from formx import notebook as nb, jobs, runner
tmp = %r
pts = [(250,200),(950,150),(1020,1350),(200,1400)]
paths = []
for i in range(5):
    q = os.path.join(tmp, f"p{i}.jpg"); open(q, "wb").write(jpg(synth([(x + i, y) for x, y in pts]))); paths.append(q)
job, _ = nb.make_job(paths, batch_images=10, gpus=2)
assert runner.gpu_count({"gpus": 2}) == 2 and runner.gpu_count({"gpus": 1}) == 1 and runner.gpu_count({"gpus": 4}) == 2
p = nb.run(job, poll=1)
assert p["state"] == "done" and p["done"] == 5, p
log = open(os.path.join(job, "worker.log")).read()
rows = jobs.read_rows(job)
assert sorted(r["image_id"] for r in rows) == ["000001","000002","000003","000004","000005"]
print("OK")
""" % (ROOT, str(tmp_path))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=ROOT, timeout=170)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout + r.stderr
