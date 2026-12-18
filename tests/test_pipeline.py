
import os, sys, io, zipfile, json, subprocess

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tests.test_imaging import synth


def jpg(im):
    b = io.BytesIO(); im.save(b, "JPEG"); return b.getvalue()


def test_end_to_end_with_fake_engine(tmp_path):
    env = dict(os.environ, FORMX_FAKE="1", WORK_DIR=str(tmp_path))
    root = os.path.join(os.path.dirname(__file__), "..")
    code = r"""
import io, os, sys, zipfile, json
sys.path.insert(0, %r)
from tests.test_imaging import synth
from tests.test_pipeline import jpg
from formx import jobs, config
good = jpg(synth([(250,200),(950,150),(1020,1350),(200,1400)]))
other = jpg(synth([(300,220),(900,180),(980,1300),(260,1350)]))
zb = io.BytesIO()
with zipfile.ZipFile(zb, 'w') as z:
    z.writestr('a.jpg', good); z.writestr('b/copy.JPG', good); z.writestr('c.jpg', other)
    z.writestr('bad.jpg', b'junk'); z.writestr('empty.png', b''); z.writestr('__MACOSX/x.jpg', b'x'); z.writestr('t.txt', b'x')
zb.seek(0)
job = jobs.new_job(); ing = jobs.Ingest(job); ing.add_zip(zb, 'z.zip'); info = ing.finish()
cfg = dict(config.DEFAULTS); cfg['batch_images'] = 2
jobs.write_json(os.path.join(job, 'config.json'), cfg)
print(json.dumps({'job': job, 'info': info}))
""" % root
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=root)
    assert out.returncode == 0, out.stderr
    meta = json.loads(out.stdout.strip().splitlines()[-1])
    assert meta["info"]["total"] == 5 and meta["info"]["duplicates"] == 1
    r = subprocess.run([sys.executable, "-m", "formx.runner", meta["job"]], capture_output=True, text=True, env=env, cwd=root, timeout=120)
    assert r.returncode == 0, r.stderr
    from formx import jobs
    os.environ["WORK_DIR"] = str(tmp_path)
    assert jobs.read_status(meta["job"])["state"] == "done"
    rows = jobs.read_rows(meta["job"])
    assert len(rows) == 5
    by = {r["source_file"]: r["status"] for r in rows}
    assert by["z.zip::bad.jpg"] == "error" and by["z.zip::empty.png"] == "error"
    assert by["z.zip::b/copy.JPG"] == "duplicate" and by["z.zip::a.jpg"] == "ok"
