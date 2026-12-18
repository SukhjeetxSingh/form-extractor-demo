
"""Processes up to --limit unfinished images of a job, then exits (frees all GPU/RAM). Resumable."""
import os
import sys
import re
import time
import argparse

from . import core, jobs, imaging, engine, calibrate


def fit_full(im, max_side=1800):
    im = im.copy()
    im.thumbnail((max_side, max_side))
    return im


def prepare(job, entry, cfg):
    path = entry["path"] if os.path.isabs(entry["path"]) else os.path.join(job, entry["path"])
    with open(path, "rb") as f:
        data = f.read()
    if not data:
        raise ValueError("empty file")
    im = imaging.open_image(data)
    quad = imaging.find_page(im)
    notes = []
    if quad is None and entry.get("scan"):
        page = fit_full(im)
        quad = False
    elif quad is None:
        if cfg["mask_enabled"] and not cfg["fallback_full_image"]:
            return None, None, notes
        page = fit_full(im)
        notes.append("page not detected - read from the whole photo (check carefully)")
    elif quad is not False:
        page = imaging.warp_page(im, quad)
    page.save(os.path.join(job, "pages", entry["id"] + ".jpg"), quality=85)
    model_img = imaging.apply_masks(page, cfg["mask_boxes"]) if cfg["mask_enabled"] and quad is not None else page
    return page, model_img, notes


def to_raw(entry, res, cfg, notes, rotation=0):
    parsed = core.parse_output(res["text"])
    if len(parsed) < 10:
        return None
    conf = core.field_confidences(parsed, res["token_ends"], res["probs"])
    values = {k: (v[0] if isinstance(v[0], str) or v[0] is None else str(v[0])) for k, v in parsed.items() if k in core.FIELDS}
    for k in (cfg["mask_skip_fields"] if cfg["mask_enabled"] else []):
        values[k], conf[k] = None, None
    return {"image_id": entry["id"], "source_file": entry["orig"], "sha1": entry["sha1"], "status": "ok",
            "values": values, "conf": {k: conf.get(k) for k in values},
            "page_ok": parsed["page_ok"][0] if "page_ok" in parsed else None,
            "signature_present": parsed["signature_present"][0] if "signature_present" in parsed else None,
            "rotation": rotation, "notes": notes, "error": None}


SR_PROMPT = (
    "This is the top-right corner of a handwritten medical form. Find the handwritten serial number: "
    "1 to 4 digits, usually not circled, on its own. Ignore every other number, date and printed text. "
    "Reply with the digits only, or NONE if there is no such number."
)


def reread_sr(eng, page, cfg):
    """Read only the top-right strip, enlarged. Returns (digits, confidence) or (None, None)."""
    box = cfg.get("sr_box") or [0.5, 0.0, 1.0, 0.14]
    strip = calibrate.crop(page, box)
    k = min(2.0, 1400 / max(strip.size))
    if k > 1:
        strip = strip.resize((int(strip.width * k), int(strip.height * k)))
    try:
        res = eng.read([strip], 12, prompt=SR_PROMPT)[0]
    except Exception as e:
        if engine.is_oom(e):
            engine.free_gpu()
        return None, None
    m = re.fullmatch(r"\D*(\d{1,4})\D*", (res.get("text") or "").strip())
    if not m:
        return None, None
    probs = res.get("probs") or []
    return m.group(1), (round(float(min(probs)), 4) if probs else None)


def apply_sr_reread(eng, raw, page, cfg):
    mode = cfg.get("sr_reread", "auto")
    if mode == "off" or raw is None:
        return raw
    old, conf = (raw.get("values") or {}).get("sr_no"), (raw.get("conf") or {}).get("sr_no")
    if mode != "always" and old and conf is not None and conf >= 0.9:
        return raw
    digits, c = reread_sr(eng, page, cfg)
    if digits:
        if old and str(old).strip() != digits:
            raw.setdefault("notes", []).append(f"serial number re-read from the top-right strip: {digits} (full-page read said {old})")
        raw["values"]["sr_no"], raw["conf"]["sr_no"] = digits, c
    return raw


def read_safe(eng, imgs, cfg):
    try:
        return eng.read(imgs, cfg["max_new_tokens"])
    except Exception as e:
        if not engine.is_oom(e):
            raise
        engine.free_gpu()
        out = []
        for im in imgs:
            try:
                out.append(eng.read([im], cfg["max_new_tokens"])[0])
            except Exception as e2:
                engine.free_gpu()
                if not engine.is_oom(e2):
                    out.append({"error": str(e2)[:200]})
                    continue
                try:
                    small = im.resize((int(im.width * 0.75), int(im.height * 0.75)))
                    out.append(eng.read([small], cfg["max_new_tokens"])[0])
                except Exception as e3:
                    engine.free_gpu()
                    out.append({"error": f"GPU out of memory ({e3.__class__.__name__})"} if engine.is_oom(e3) else {"error": str(e3)[:200]})
        return out


def make_autosaver(job, cfg):
    """Returns save(force=False): rewrites the Excel after pages are read. Never raises (errors go to autosave.log)."""
    if not cfg.get("autosave_dir"):
        return lambda force=False: None
    state = {"last": 0.0, "dur": 0.0, "master": None, "loaded": False}

    def save(force=False):
        if not force and time.time() - state["last"] < max(float(cfg.get("autosave_seconds", 15)), 5 * state["dur"]):
            return
        t0 = time.time()
        try:
            from . import notebook
            if not state["loaded"]:
                state["loaded"] = True
                if cfg.get("master_path"):
                    from . import master
                    state["master"] = master.load_master(cfg["master_path"])
            notebook.autosave(job, cfg, state["master"])
        except Exception as e:
            with open(os.path.join(job, "autosave.log"), "a") as f:
                f.write(f"{time.strftime('%H:%M:%S')} {e.__class__.__name__}: {str(e)[:300]}\n")
        state["last"] = time.time()
        state["dur"] = state["last"] - t0

    return save


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--shard", default="0/1", help="k/n: read only pages whose number % n == k (one shard per GPU)")
    a = ap.parse_args()
    job = a.job
    cfg = jobs.read_json(os.path.join(job, "config.json"), {})
    manifest = jobs.read_json(os.path.join(job, "manifest.json"), [])
    done = jobs.done_ids(job)
    k, n = (int(x) for x in a.shard.split("/"))
    todo = [m for m in manifest if m["id"] not in done and int(m["id"]) % n == k][: a.limit]
    if not todo:
        return 0
    try:
        eng = engine.load(cfg["model"], cfg["quant"])
    except engine.FatalEngineError as e:
        with open(os.path.join(job, "fatal.txt"), "w") as f:
            f.write(str(e)[:500])
        return 3
    stop = os.path.join(job, "STOP")
    gb = max(1, int(cfg["gen_batch"]))
    save = make_autosaver(job, cfg)
    for i in range(0, len(todo), gb):
        if os.path.exists(stop):
            break
        ready = []
        for entry in todo[i:i + gb]:
            t0 = time.time()
            try:
                page, model_img, notes = prepare(job, entry, cfg)
            except Exception as e:
                jobs.append_row(job, {"image_id": entry["id"], "source_file": entry["orig"], "sha1": entry["sha1"],
                                      "status": "error", "error": f"cannot read image ({e.__class__.__name__}: {str(e)[:120]})",
                                      "values": {}, "conf": {}})
                continue
            if page is None:
                jobs.append_row(job, {"image_id": entry["id"], "source_file": entry["orig"], "sha1": entry["sha1"],
                                      "status": "page_not_found", "error": None, "values": {}, "conf": {}})
                continue
            ready.append((entry, model_img, notes, t0))
        if not ready:
            continue
        results = read_safe(eng, [r[1] for r in ready], cfg)
        for (entry, model_img, notes, t0), res in zip(ready, results):
            raw = None if "error" in res else to_raw(entry, res, cfg, notes)
            if raw is not None and raw["page_ok"] is False:
                for rot in (180, 90, 270):
                    r2 = read_safe(eng, [model_img.rotate(rot, expand=True)], cfg)[0]
                    cand = None if "error" in r2 else to_raw(entry, r2, cfg, notes, rotation=rot)
                    if cand is not None and cand["page_ok"] is not False:
                        raw = cand
                        break
            raw = apply_sr_reread(eng, raw, model_img, cfg)
            if raw is None:
                raw = {"image_id": entry["id"], "source_file": entry["orig"], "sha1": entry["sha1"], "status": "error",
                       "error": res.get("error") or "model output could not be parsed", "values": {}, "conf": {}}
            raw["seconds"] = round(time.time() - t0, 1)
            jobs.append_row(job, raw)
            save()
    save(force=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
