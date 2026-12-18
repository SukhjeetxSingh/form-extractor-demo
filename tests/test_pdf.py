
import os, sys, io, zipfile, subprocess, json
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PIL import Image, ImageDraw
from tests.test_imaging import synth
from tests.test_pipeline import jpg

ROOT = os.path.join(os.path.dirname(__file__), "..")


def scan_page(n):
    im = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([60, 60, 1180, 1690], outline="black", width=3)
    d.text((100 + n * 7, 120 + n * 11), f"form {n}", fill="black")
    for k in range(8):
        d.line([100, 300 + k * 150, 1100, 300 + k * 150], fill="black", width=2)
    return im


def make_pdf(path, pages):
    ims = [scan_page(n) for n in pages]
    ims[0].save(path, "PDF", save_all=True, append_images=ims[1:], resolution=150)


def test_pdfs_zip_and_photos_end_to_end(tmp_path):
    p1, p2 = str(tmp_path / "batch1.pdf"), str(tmp_path / "batch2.pdf")
    make_pdf(p1, [1, 2, 3]); make_pdf(p2, [4, 5])
    bad = str(tmp_path / "broken.pdf"); open(bad, "wb").write(b"%PDF-1.4 junk")
    photo = str(tmp_path / "photo.jpg"); open(photo, "wb").write(jpg(synth([(250, 200), (950, 150), (1020, 1350), (200, 1400)])))
    zp = str(tmp_path / "all.zip")
    with zipfile.ZipFile(zp, "w") as z:
        z.write(p2, "sub/inner.pdf")
    code = r"""
import os, sys, json
sys.path.insert(0, %r)
from formx import notebook as nb, jobs
job, info = nb.make_job(%r, None, batch_images=2)
print(json.dumps(info))
man = jobs.read_json(os.path.join(job, "manifest.json"))
print(json.dumps([m["orig"] for m in man]))
p = nb.run(job, poll=1)
rows = jobs.read_rows(job)
print(json.dumps({"state": p["state"], "n": len(rows), "notes": [r.get("notes") for r in rows if r.get("status") == "ok"],
                  "status": [r["status"] for r in rows]}))
""" % (ROOT, [p1, p2, bad, photo, zp])
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT,
                       env=dict(os.environ, FORMX_FAKE="1", WORK_DIR=str(tmp_path / "w")), timeout=150)
    assert r.returncode == 0, r.stderr
    lines = r.stdout.strip().splitlines()
    info = json.loads([l for l in lines if l.startswith("{") and '"total"' in l][0])
    origs = json.loads([l for l in lines if l.startswith("[")][0])
    res = json.loads(lines[-1])
    assert info["total"] == 8 and info["duplicates"] == 2, info  # 3+2 PDF pages, 1 photo, 2 zip PDF pages (same as batch2 -> duplicates)
    assert "batch1.pdf::p001" in origs and "batch1.pdf::p003" in origs and "all.zip::sub/inner.pdf::p002" in origs
    assert any("broken.pdf" in x for x in info["ignored"])
    assert res["state"] == "done" and res["n"] == 8 and res["status"].count("ok") == 6 and res["status"].count("duplicate") == 2, res
    assert all(n == [] for n in res["notes"]), res["notes"]
