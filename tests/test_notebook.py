
import os, sys, io, json, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
ROOT = os.path.join(os.path.dirname(__file__), "..")


def test_notebook_flow_end_to_end(tmp_path):
    env = dict(os.environ, FORMX_FAKE="1", WORK_DIR=str(tmp_path / "work"))
    code = r"""
import os, sys, json, io
sys.path.insert(0, %r)
from tests.test_imaging import synth
from tests.test_pipeline import jpg
from formx import notebook as nb, learn, jobs
tmp = %r
for i, pts in enumerate([[(250,200),(950,150),(1020,1350),(200,1400)], [(300,220),(900,180),(980,1300),(260,1350)], [(280,210),(930,170),(1000,1330),(230,1380)]]):
    open(os.path.join(tmp, f"p{i}.jpg"), "wb").write(jpg(synth(pts)))
job, info = nb.make_job([os.path.join(tmp, f"p{i}.jpg") for i in range(3)], batch_images=2)
p = nb.run(job, poll=1)
assert p["state"] == "done" and p["done"] == 3, p
path, df, summ = nb.save_excel(job, os.path.join(tmp, "out"))
assert len(df) == 3 and os.path.getsize(path) > 3000
# corrected Excel: change one cell and import it twice (second time must not double count)
from openpyxl import load_workbook
wb = load_workbook(path); ws = wb["Data"]
hdr = [c.value for c in ws[1]]
ws.cell(2, hdr.index("cvs") + 1).value = "NAO"
wb.save(os.path.join(tmp, "fixed.xlsx"))
os.environ["X"] = "1"
learn.KNOW_PATH = os.path.join(tmp, "know.json")
table, stats, know = nb.learn_from_files([os.path.join(tmp, "fixed.xlsx")])
assert stats[0]["rows_changed"] == 1 and know["forms_verified"] == 3, (stats, know)
table2, stats2, know2 = nb.learn_from_files([os.path.join(tmp, "fixed.xlsx")])
assert stats2[0]["already_learned_before"] is True and know2["forms_verified"] == 3
print("OK")
""" % (ROOT, str(tmp_path))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=ROOT, timeout=150)
    assert r.returncode == 0 and "OK" in r.stdout, r.stdout + r.stderr
