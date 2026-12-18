"""Helpers called by notebooks/extract_forms.ipynb. No web UI: everything runs from notebook cells."""
import os
import sys
import json
import time
import shutil
import tempfile
import subprocess
from datetime import datetime

from . import core, config, jobs, learn

END_STATES = ("done", "error", "stopped", "interrupted")


def make_job(files=(), folder=None, file_order=None, skip_pages=None, **overrides):
    """Create a job from uploaded files / ZIPs (paths) and/or a folder. Returns (job_path, info)."""
    job = jobs.new_job()
    ing = jobs.Ingest(job, order=file_order, skip_pages=skip_pages)
    for p in sorted(files, key=lambda x: jobs.order_key(x, file_order)):
        if os.path.basename(p).lower().endswith(".zip"):
            with open(p, "rb") as f:
                ing.add_zip(f, os.path.basename(p))
        else:
            ing.add_path(p)
    if folder:
        if not os.path.isdir(folder):
            shutil.rmtree(job, ignore_errors=True)
            raise ValueError(f"Folder not found: {folder}")
        ing.add_folder(folder)
    info = ing.finish()
    if info["total"] - info["duplicates"] == 0:
        shutil.rmtree(job, ignore_errors=True)
        raise ValueError("No readable images found. Ignored: " + str(info["ignored"][:5]))
    cfg = dict(config.DEFAULTS)
    cfg.update(overrides)
    cfg["file_order"] = list(file_order or [])
    jobs.write_json(os.path.join(job, "config.json"), cfg)
    jobs.write_status(job, state="queued", total=info["total"], message="")
    return job, info


def start(job):
    """Start (or resume) the background reader. Safe to call twice: a second runner exits at once."""
    log = open(os.path.join(job, "runner.log"), "a")
    subprocess.Popen([sys.executable, "-m", "formx.runner", job], cwd=config.ROOT, stdout=log, stderr=subprocess.STDOUT,
                     start_new_session=True, env=os.environ.copy())


def progress(job):
    status = jobs.read_status(job)
    rows = jobs.read_rows(job)
    total = status.get("total") or len(jobs.read_json(os.path.join(job, "manifest.json"), []))
    state = status.get("state", "new")
    if state in ("running", "queued") and not jobs.pid_alive(status.get("pid")) and time.time() - status.get("updated", 0) > 20:
        state = "interrupted"
    secs = [r["seconds"] for r in rows if r.get("seconds")]
    cfg = jobs.read_json(os.path.join(job, "config.json"), {})
    eta = None
    if secs and total > len(rows):
        eta = round((total - len(rows)) * (sum(secs) / len(secs)) / max(1, cfg.get("gen_batch", 1)) / max(1, cfg.get("gpus", 1)) / 60)
    return {"done": len(rows), "total": total, "state": state, "message": status.get("message", ""), "eta_min": eta}


def run(job, poll=20, max_minutes=None, store=None):
    """Start the reader if needed and print progress until it finishes. Re-run this call to resume after an interruption."""
    p = progress(job)
    if p["state"] != "done":
        start(job)
        time.sleep(3)
    t0, last = time.time(), None
    syncer = None
    if store is not None:
        from . import checkpoint
        syncer = checkpoint.Syncer(job, store)
    while True:
        p = progress(job)
        if syncer:
            err = syncer.sync()
            if err:
                print("checkpoint upload failed:", err, flush=True)
        line = f"{p['done']}/{p['total']} read - {p['state']}" + (f" - about {p['eta_min']} min left" if p["eta_min"] else "")
        if line != last:
            print(line + (f"  ({p['message']})" if p["message"] else ""), flush=True)
            last = line
        if p["state"] in END_STATES:
            return p
        if max_minutes and time.time() - t0 > max_minutes * 60:
            print("Still running in the background. Run this cell again to keep watching.")
            return p
        time.sleep(poll)


def stop(job):
    open(os.path.join(job, "STOP"), "w").close()


def retry_errors(job):
    """Remove error rows so the next run() reads those pages again. Returns how many were removed."""
    p = os.path.join(job, "rows.jsonl")
    if not os.path.exists(p):
        return 0
    keep, removed = [], 0
    with open(p, encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("status") == "error":
                removed += 1
            else:
                keep.append(line if line.endswith("\n") else line + "\n")
    with open(p, "w", encoding="utf-8") as f:
        f.writelines(keep)
    jobs.write_status(job, state="queued", message="")
    return removed


def build(job, threshold=0.85, default_exam_date=None, master=None):
    cfg = jobs.read_json(os.path.join(job, "config.json"), dict(config.DEFAULTS))
    raws, _, _ = learn.apply(job, jobs.read_rows(job))
    skip = tuple(cfg.get("mask_skip_fields", [])) if cfg.get("mask_enabled") else ()
    know = learn.load()
    df, summ = core.build_dataframe(raws, threshold, 0.15, default_exam_date or None, skip, fixes=know["fixes"],
                                    sort_by=cfg.get("sort_by", "source"))
    if master is not None:
        from . import master as master_mod
        df = master_mod.apply_master(df, master)
    return df, summ


def save_excel(job, out_dir, threshold=0.85, default_exam_date=None, master=None, raw_sheets=True):
    """master: DataFrame from formx.master.load_master (optional). raw_sheets: add 'Model raw' and 'Confidence' sheets."""
    df, summ = build(job, threshold, default_exam_date, master)
    cfg = jobs.read_json(os.path.join(job, "config.json"), {})
    name = os.path.basename(job)
    meta = {"job": name, "generated": datetime.now().strftime("%Y-%m-%d %H:%M"), "confidence threshold": threshold,
            "model": cfg.get("model"), "masked": cfg.get("mask_enabled")}
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"extracted_{name}.xlsx")
    with open(path, "wb") as f:
        f.write(core.to_excel(df, summ, meta))
    if raw_sheets:
        from . import review
        review.add_raw_sheets(path, job, df, threshold)
    return path, df, summ


def autosave(job, cfg, master_df=None):
    """Rewrite the Excel in cfg['autosave_dir'] from everything read so far (atomic replace). Returns the path."""
    out_dir = cfg.get("autosave_dir")
    if not out_dir:
        return None
    os.makedirs(out_dir, exist_ok=True)
    tmp = tempfile.mkdtemp(dir=out_dir, prefix=".tmp_")
    try:
        path, _, _ = save_excel(job, tmp, cfg.get("threshold", 0.85), cfg.get("default_exam_date"), master=master_df)
        final = os.path.join(out_dir, os.path.basename(path))
        os.replace(path, final)
        return final
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def show_flagged(job, df, start=0, count=5, width=650):
    """Display straightened pages of flagged rows with the reason, so you can fix them in Excel."""
    from IPython.display import display, Image, Markdown
    flagged = df[df["needs_verification"]].iloc[start:start + count]
    if flagged.empty:
        print("No flagged rows in this range.")
        return
    for _, r in flagged.iterrows():
        sr = r["sr_no"] if r["sr_no"] == r["sr_no"] else "?"
        display(Markdown(f"**sr_no {sr}** - {r['source_file']}  \nWhy flagged: {r['flag_reason']}"))
        img = os.path.join(job, "pages", f"{r['image_id']}.jpg")
        if os.path.exists(img):
            display(Image(filename=img, width=width))


def learn_from_files(paths, mark_all_verified=True, write=True):
    """Compare corrected Excel files with the model output inside them. Returns (accuracy table, per-file stats, knowledge)."""
    know = learn.load()
    all_corr, all_raws, all_ver, stats = [], [], set(), []
    for p in paths:
        with open(p, "rb") as f:
            data = f.read()
        try:
            res = learn.import_corrected(data, mark_all_verified)
        except Exception as e:
            stats.append({"file": os.path.basename(p), "error": str(e)})
            continue
        new = res["job"] not in know["seen_jobs"]
        if new:
            know = learn.updated_knowledge(res["job"], res["raws"], res["corrections"], base=know)
        stats.append({"file": os.path.basename(p), "job": res["job"], "already_learned_before": not new, **res["stats"]})
        all_corr += res["corrections"]
        all_raws += res["raws"]
        all_ver |= {r["image_id"] for r in res["raws"] if r.get("verified")}
    table = learn.accuracy(all_raws, all_corr, all_ver) if all_raws else None
    if write and all_raws:
        with open(learn.KNOW_PATH, "w", encoding="utf-8") as f:
            json.dump(know, f, indent=1, ensure_ascii=False)
    return table, stats, know


def push_knowledge(repo, token, branch="main"):
    """Commit formx/knowledge.json (wording and repeated misreads only; no names or photos) to the private repo."""
    root = config.ROOT

    def git(*a):
        return subprocess.run(["git", "-C", root, *a], capture_output=True, text=True)

    git("config", "user.email", "colab@example.invalid")
    git("config", "user.name", "Colab learner")
    git("add", "formx/knowledge.json")
    if git("diff", "--cached", "--quiet").returncode == 0:
        return "Nothing new to save."
    git("commit", "-m", "Update learned wording")
    url = f"https://x-access-token:{token}@github.com/{repo}.git"
    r = git("push", url, f"HEAD:{branch}")
    if r.returncode:
        return "Push failed (token needs write access to Contents). Download knowledge.json and upload it on GitHub instead."
    return "knowledge.json saved to GitHub."
