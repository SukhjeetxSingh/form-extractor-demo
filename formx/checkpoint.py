"""Checkpoint: copy each finished page (rows.jsonl) and the Excel to a safe place, and restore them in a new session.

Stores (same two methods): DirStore(path) - any folder, e.g. a mounted Google Drive folder on Colab;
DriveStore(token_json, folder_name) - Google Drive API, for Kaggle (no mount there).
"""
import os
import io
import json
import shutil

from . import jobs

ROWS = "rows.jsonl"


class DirStore:
    def __init__(self, path):
        self.path = path
        os.makedirs(path, exist_ok=True)

    def put(self, local, name):
        tmp = os.path.join(self.path, name + ".tmp")
        shutil.copyfile(local, tmp)
        os.replace(tmp, os.path.join(self.path, name))

    def get(self, name, local):
        src = os.path.join(self.path, name)
        if not os.path.exists(src):
            return False
        shutil.copyfile(src, local)
        return True


class DriveStore:
    """Google Drive API with an authorised-user token (JSON text). Needs: pip install google-api-python-client google-auth."""

    def __init__(self, token_json, folder_name="formx_checkpoint", parent_name=None):
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        info = json.loads(token_json) if isinstance(token_json, str) else token_json
        creds = Credentials.from_authorized_user_info(info, ["https://www.googleapis.com/auth/drive.file"])
        self.svc = build("drive", "v3", credentials=creds, cache_discovery=False)
        parent = None
        for part in ([x for x in str(parent_name).split("/") if x] if parent_name else []):
            parent = self._folder(part, parent)
        self.folder = self._folder(folder_name, parent)

    def _folder(self, name, parent):
        q = f"name = '{name}' and trashed = false and mimeType = 'application/vnd.google-apps.folder'" + (f" and '{parent}' in parents" if parent else "")
        r = self.svc.files().list(q=q, fields="files(id)", pageSize=1).execute().get("files", [])
        if r:
            return r[0]["id"]
        body = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
        if parent:
            body["parents"] = [parent]
        return self.svc.files().create(body=body, fields="id").execute()["id"]

    def _find(self, name, parent):
        q = f"name = '{name}' and trashed = false" + (f" and '{parent}' in parents" if parent else " and mimeType = 'application/vnd.google-apps.folder'")
        r = self.svc.files().list(q=q, fields="files(id)", pageSize=1).execute().get("files", [])
        return r[0]["id"] if r else None

    def put(self, local, name):
        from googleapiclient.http import MediaFileUpload
        media = MediaFileUpload(local, resumable=False)
        fid = self._find(name, self.folder)
        if fid:
            self.svc.files().update(fileId=fid, media_body=media).execute()
        else:
            self.svc.files().create(body={"name": name, "parents": [self.folder]}, media_body=media, fields="id").execute()

    def get(self, name, local):
        from googleapiclient.http import MediaIoBaseDownload
        fid = self._find(name, self.folder)
        if not fid:
            return False
        buf = io.BytesIO()
        dl = MediaIoBaseDownload(buf, self.svc.files().get_media(fileId=fid))
        done = False
        while not done:
            _, done = dl.next_chunk()
        with open(local, "wb") as f:
            f.write(buf.getvalue())
        return True


class Syncer:
    """Call .sync() often; it uploads only when something changed. Never raises."""

    def __init__(self, job, store):
        self.job, self.store = job, store
        self.last = {}
        self.error = None

    def _push(self, path, name):
        if not os.path.exists(path):
            return
        sig = (os.path.getsize(path), int(os.path.getmtime(path)))
        if self.last.get(name) != sig:
            self.store.put(path, name)
            self.last[name] = sig

    def sync(self):
        try:
            self._push(os.path.join(self.job, ROWS), ROWS)
            cfg = jobs.read_json(os.path.join(self.job, "config.json"), {})
            d = cfg.get("autosave_dir")
            if d and os.path.isdir(d):
                for f in os.listdir(d):
                    if f.lower().endswith(".xlsx") and not f.startswith("~"):
                        self._push(os.path.join(d, f), "latest.xlsx")
                        break
            self.error = None
        except Exception as e:
            self.error = f"{e.__class__.__name__}: {e}"
        return self.error


def restore(job, store):
    """Copy finished pages from the store into this new job (matched by page content, then by file::page name).
    Pages that failed earlier are not restored, so they are read again. Returns the number of pages restored."""
    tmp = os.path.join(job, "checkpoint_rows.jsonl")
    if not store.get(ROWS, tmp):
        return 0
    old = []
    with open(tmp, encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
                if r.get("status") != "error":
                    old.append(r)
            except Exception:
                continue
    os.remove(tmp)
    by_sha = {r.get("sha1"): r for r in old if r.get("sha1")}
    by_name = {r.get("source_file"): r for r in old}
    have = jobs.done_ids(job)
    n = 0
    for m in jobs.read_json(os.path.join(job, "manifest.json"), []):
        if m.get("dup_of") or m["id"] in have:
            continue
        r = by_sha.get(m["sha1"]) or by_name.get(m["orig"])
        if r:
            r = dict(r, image_id=m["id"], source_file=m["orig"], sha1=m["sha1"])
            jobs.append_row(job, r)
            n += 1
    if n:
        jobs.write_status(job, state="queued", message=f"{n} pages restored from checkpoint")
    return n


def clean(x):
    return "".join("_" if c in '\\/:*?"<>|' else c for c in str(x).strip())


PLATFORMS = ("Colab", "Kaggle")


def platform_dir(main, company, platform):
    return os.path.join(main, clean(company).upper(), f"Company Extracted Data - {platform}")


def company_store(main, company, run, platform="Colab"):
    """Layout: <main>/<COMPANY>/Company Extracted Data - <platform>/<run>/ (rows.jsonl, latest.xlsx)
    and <main>/<COMPANY>/Master<COMPANY>.xlsx (both platforms combined)."""
    if not clean(company) or not clean(run):
        raise ValueError("COMPANY and RUN_NAME must not be empty")
    return DirStore(os.path.join(platform_dir(main, company, platform), clean(run)))


def build_master(main, company, threshold=0.85, default_exam_date=None, platforms=PLATFORMS):
    """Rebuild <main>/<COMPANY>/Master<COMPANY>.xlsx from every run of that company on every platform.
    Same page (same photo content) in two runs = one row, newest run wins. Returns (path, rows, runs)."""
    import pandas as pd
    from . import core, learn
    co = clean(company).upper()
    found = []
    for plat in platforms:
        d = platform_dir(main, company, plat)
        if not os.path.isdir(d):
            continue
        for r in os.listdir(d):
            fp = os.path.join(d, r, ROWS)
            if os.path.exists(fp):
                found.append((os.path.getmtime(fp), plat, r, fp))
    found.sort()
    best = {}
    for _, plat, run, fp in found:
        with open(fp, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("status") == "error" or not r.get("values"):
                    continue
                r["image_id"] = f"{plat}:{run}:{r.get('image_id')}"
                best[r.get("sha1") or f"{plat}:{run}:{r.get('source_file')}"] = r
    know = learn.load()
    df, summ = core.build_dataframe(list(best.values()), threshold, 0.15, default_exam_date or None, (), fixes=know["fixes"], sort_by="source")
    meta = {"company": co, "runs": ", ".join(f"{t}/{r}" for _, t, r, _ in found), "generated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M"),
            "confidence threshold": threshold}
    path = os.path.join(main, co, f"Master{co}.xlsx")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(core.to_excel(df, summ, meta))
    os.replace(tmp, path)
    return path, len(df), len(found)


def company_from_files(paths):
    """Company = text before the first underscore in each file name (ABC_batch1.pdf -> ABC). All files must give the same company."""
    found = {}
    for p in paths:
        stem = os.path.basename(p)
        if "_" not in stem:
            raise ValueError(f"'{stem}' has no company prefix. Rename it like COMPANY_anything.pdf (for example ABC_batch1.pdf), or set COMPANY by hand.")
        found.setdefault(clean(stem.split("_", 1)[0]).upper(), []).append(stem)
    if len(found) != 1:
        raise ValueError("These files belong to different companies: " + "; ".join(f"{k}: {v}" for k, v in found.items()) + ". Upload one company at a time.")
    return next(iter(found))


def run_name_from_files(paths):
    """Same files -> same run name, so a reset session continues the same run. Different or re-scanned files -> a new name."""
    import hashlib
    h = hashlib.sha1()
    for p in sorted(paths, key=lambda q: os.path.basename(q).lower()):
        h.update(os.path.basename(p).encode())
        with open(p, "rb") as f:
            h.update(f.read(1 << 20))
        h.update(str(os.path.getsize(p)).encode())
    stems = "+".join(os.path.splitext(os.path.basename(p))[0].split("_", 1)[-1] for p in sorted(paths, key=lambda q: os.path.basename(q).lower()))
    stems = clean(stems)
    while "__" in stems:
        stems = stems.replace("__", "_")
    return stems.strip("_-")[:40] + "-" + h.hexdigest()[:6]
