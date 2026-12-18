
"""Job folders: ingest images safely, append-only results, status files."""
import os
import re
import json
import time
import uuid
import hashlib
import zipfile
import tempfile

from . import config

IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif")
MAX_FILES = 5000
MAX_ENTRY_BYTES = 80 * 1024 * 1024
DOC_EXT = IMG_EXT + (".pdf",)
MAX_PDF_BYTES = 1024 * 1024 * 1024
PDF_DPI = 300
MAX_PDF_SIDE = 3600


def natural_key(s):
    """'2.pdf' sorts before '10.pdf'."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(s))]


def order_key(name, order=None):
    """Files named in `order` come first, in that order; all others follow in natural order."""
    base = os.path.basename(str(name).replace("\\", "/"))
    order = list(order or [])
    return (order.index(base) if base in order else len(order), natural_key(name))


def new_job():
    jid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    path = os.path.join(config.work_root(), jid)
    os.makedirs(os.path.join(path, "images"))
    os.makedirs(os.path.join(path, "pages"))
    return path


def list_jobs():
    root = config.work_root()
    return sorted((d for d in os.listdir(root) if os.path.isfile(os.path.join(root, d, "manifest.json"))), reverse=True)


def _atomic_write(path, text):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, obj):
    _atomic_write(path, json.dumps(obj))


def append_row(job, row):
    """Safe when two readers (one per GPU) append at the same time."""
    with open(os.path.join(job, "rows.jsonl"), "a", encoding="utf-8") as f:
        try:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        except Exception:
            pass
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
        f.flush()


def read_rows(job):
    """Last record per image_id wins; a half-written last line is ignored."""
    out = {}
    p = os.path.join(job, "rows.jsonl")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
                out[r["image_id"]] = r
            except Exception:
                continue
    return list(out.values())


def done_ids(job):
    return {r["image_id"] for r in read_rows(job)}


def read_status(job):
    return read_json(os.path.join(job, "status.json"), {"state": "new"})


def write_status(job, **kw):
    s = read_status(job)
    s.update(kw)
    s["updated"] = time.time()
    write_json(os.path.join(job, "status.json"), s)


def pid_alive(pid):
    if not pid:
        return False
    pid = int(pid)
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return code.value == 259
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


class Ingest:
    def __init__(self, job, order=None, skip_pages=None):
        self.job = job
        self.order = list(order or [])
        self.skip_pages = dict(skip_pages or {})
        self.manifest = read_json(os.path.join(job, "manifest.json"), [])
        self.seen = {m["sha1"]: m["id"] for m in self.manifest if not m.get("dup_of")}
        self.ignored = []
        self.n_dup = 0

    def _next_id(self):
        return f"{len(self.manifest) + 1:06d}"

    def _ok_name(self, name):
        base = os.path.basename(name.replace("\\", "/"))
        if not base or base.startswith(".") or "__MACOSX" in name:
            return False
        if not base.lower().endswith(DOC_EXT):
            self.ignored.append(name)
            return False
        return True

    def _add(self, orig, data=None, path=None, scan=False):
        if len(self.manifest) >= MAX_FILES:
            self.ignored.append(f"{orig} (limit {MAX_FILES} files)")
            return
        if data is None:
            with open(path, "rb") as f:
                data = f.read()
        sha = hashlib.sha1(data).hexdigest()
        iid = self._next_id()
        entry = {"id": iid, "orig": orig, "sha1": sha, "dup_of": None}
        if scan:
            entry["scan"] = True
        if sha in self.seen and len(data) > 0:
            entry["dup_of"] = self.seen[sha]
            self.n_dup += 1
        else:
            ext = os.path.splitext(orig)[1].lower() or ".jpg"
            if path and os.path.abspath(path).startswith(os.path.abspath(self.job)):
                entry["path"] = os.path.relpath(path, self.job)
            elif path:
                entry["path"] = os.path.abspath(path)
            else:
                rel = os.path.join("images", iid + ext)
                with open(os.path.join(self.job, rel), "wb") as f:
                    f.write(data)
                entry["path"] = rel
            self.seen[sha] = iid
        self.manifest.append(entry)

    def _add_pdf(self, orig, data=None, path=None):
        """Every PDF page becomes one JPEG image (one form per page). Pages are rendered one at a time."""
        import io
        try:
            import pypdfium2 as pdfium
            pdf = pdfium.PdfDocument(data if data is not None else path)
        except Exception as e:
            self.ignored.append(f"{orig} (cannot open PDF: {e.__class__.__name__})")
            return
        try:
            skip = int(self.skip_pages.get(os.path.basename(str(orig).replace("\\", "/").split("::")[-1]), 0))
            for i in range(skip, len(pdf)):
                try:
                    page = pdf[i]
                    w, h = page.get_size()
                    scale = min(PDF_DPI / 72.0, MAX_PDF_SIDE / max(w, h, 1))
                    im = page.render(scale=scale).to_pil().convert("RGB")
                    buf = io.BytesIO()
                    im.save(buf, "JPEG", quality=92)
                    self._add(f"{orig}::p{i + 1:03d}", data=buf.getvalue(), scan=True)
                except Exception as e:
                    self.ignored.append(f"{orig} page {i + 1} ({e.__class__.__name__})")
        finally:
            pdf.close()

    def add_bytes(self, name, data):
        if self._ok_name(name):
            if name.lower().endswith(".pdf"):
                self._add_pdf(name, data=data)
            else:
                self._add(name, data=data)

    def add_path(self, path):
        """One file on disk: an image, or a PDF (read straight from disk)."""
        name = os.path.basename(path)
        if not self._ok_name(name):
            return
        if name.lower().endswith(".pdf"):
            self._add_pdf(name, path=path)
        else:
            self._add(name, path=path)

    def add_zip(self, fileobj, zipname="zip"):
        try:
            z = zipfile.ZipFile(fileobj)
        except zipfile.BadZipFile:
            self.ignored.append(f"{zipname} (not a valid zip)")
            return
        for info in sorted(z.infolist(), key=lambda i: order_key(i.filename, self.order)):
            if info.is_dir() or not self._ok_name(info.filename):
                continue
            is_pdf = info.filename.lower().endswith(".pdf")
            if info.file_size > (MAX_PDF_BYTES if is_pdf else MAX_ENTRY_BYTES):
                self.ignored.append(f"{info.filename} (too large)")
                continue
            try:
                if is_pdf:
                    self._add_pdf(f"{zipname}::{info.filename}", data=z.read(info))
                else:
                    self._add(f"{zipname}::{info.filename}", data=z.read(info))
            except Exception as e:
                self.ignored.append(f"{info.filename} ({e})")

    def add_folder(self, folder):
        for dp, dn, fn in os.walk(folder):
            dn[:] = sorted((d for d in dn if not d.startswith(".")), key=natural_key)
            for f in sorted(fn, key=lambda x: order_key(x, self.order)):
                full = os.path.join(dp, f)
                if self._ok_name(full):
                    try:
                        if f.lower().endswith(".pdf"):
                            self._add_pdf(os.path.relpath(full, folder), path=full)
                        else:
                            self._add(os.path.relpath(full, folder), path=full)
                    except Exception as e:
                        self.ignored.append(f"{full} ({e})")

    def finish(self):
        write_json(os.path.join(self.job, "manifest.json"), self.manifest)
        by_id = {m["id"]: m for m in self.manifest}
        for m in self.manifest:
            if m.get("dup_of"):
                append_row(self.job, {"image_id": m["id"], "source_file": m["orig"], "sha1": m["sha1"],
                                      "status": "duplicate", "error": by_id[m["dup_of"]]["orig"], "values": {}, "conf": {}})
        return {"total": len(self.manifest), "duplicates": self.n_dup, "ignored": self.ignored}
