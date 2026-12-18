
"""Detached job driver: runs worker sessions of N images each until everything is done. Safe to re-launch (resume)."""
import os
import sys
import subprocess
import time

from . import jobs, config


def gpu_count(cfg):
    """How many GPUs to use: cfg['gpus'] (1 = default), but never more than the machine has."""
    want = int(cfg.get("gpus") or 1)
    if want <= 1:
        return 1
    try:
        out = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True).stdout
        have = sum(1 for line in out.splitlines() if line.startswith("GPU "))
    except Exception:
        have = 1
    return max(1, min(want, have))


def main():
    job = sys.argv[1]
    lock = os.path.join(job, "runner.pid")
    old = jobs.read_json(lock, {}).get("pid")
    if old and old != os.getpid() and jobs.pid_alive(old):
        return 0
    jobs.write_json(lock, {"pid": os.getpid()})
    stop = os.path.join(job, "STOP")
    if os.path.exists(stop):
        os.remove(stop)
    fatal = os.path.join(job, "fatal.txt")
    if os.path.exists(fatal):
        os.remove(fatal)
    cfg = jobs.read_json(os.path.join(job, "config.json"), {})
    manifest = jobs.read_json(os.path.join(job, "manifest.json"), [])
    jobs.write_status(job, state="running", total=len(manifest), pid=os.getpid(), message="", started=time.time())
    log = open(os.path.join(job, "worker.log"), "a")
    while True:
        done = jobs.done_ids(job)
        todo = [m for m in manifest if m["id"] not in done]
        if not todo:
            jobs.write_status(job, state="done", message="")
            return 0
        if os.path.exists(stop):
            jobs.write_status(job, state="stopped", message="Stopped by user - press Resume to continue")
            return 0
        jobs.write_status(job, state="running", message=f"Starting a session of up to {cfg['batch_images']} images (model loading takes 1-3 min)")
        n = gpu_count(cfg)
        procs = []
        for k in range(n):
            env = os.environ.copy()
            if n > 1:
                env["CUDA_VISIBLE_DEVICES"] = str(k)
            procs.append(subprocess.Popen([sys.executable, "-m", "formx.worker", job, "--limit", str(cfg["batch_images"]), "--shard", f"{k}/{n}"],
                                          cwd=config.ROOT, stdout=log, stderr=log, env=env))
        codes = [p.wait() for p in procs]
        rc = 3 if all(c == 3 for c in codes) else (max(codes) if any(c not in (0, 3) for c in codes) else 0)
        if rc == 3:
            msg = open(fatal).read() if os.path.exists(fatal) else "model could not start"
            jobs.write_status(job, state="error", message=msg)
            return 3
        if len(jobs.done_ids(job)) == len(done) and not os.path.exists(stop):
            first = todo[0]
            jobs.append_row(job, {"image_id": first["id"], "source_file": first["orig"], "sha1": first["sha1"],
                                  "status": "error", "error": f"worker crashed (exit code {rc}), probably out of memory",
                                  "values": {}, "conf": {}})


if __name__ == "__main__":
    sys.exit(main())
