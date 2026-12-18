
"""Builds the 12 synthetic handwritten sample forms (PNG) and their ground truth. Run from the repo root:
    python demo/make_samples.py
"""
import os
import sys
import json
import random

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from synth import make_form

FIRST = ["Rahul", "Anita", "Suresh", "Meena", "Imran", "Kavita", "Deepak", "Farida", "Mahesh", "Pooja", "Vikram", "Sunita"]
LAST = ["Verma", "Patel", "Nair", "Sharma", "Khan", "Joshi", "Singh", "Desai", "Rao", "Mehta", "Gupta", "Iyer"]
NOTES = ["NAD", "N.A.D", "N A D", "Wt high", "advised diet", "BP high - review", "Fit", "K/C/O DM", "-"]


def build_samples(n=12, seed=11):
    rnd = random.Random(seed)
    rows = []
    for i in range(n):
        h = rnd.randint(150, 182)
        w = rnd.randint(52, 108)
        v = {
            "sr_no": str(i + 1), "name": f"{rnd.choice(FIRST)} {rnd.choice(LAST)}", "ec_no": f"2000{rnd.randint(100, 9999):04d}",
            "exam_date": "15/12/2026", "dob": f"{rnd.randint(1, 28):02d}/{rnd.randint(1, 12):02d}/{rnd.randint(1965, 1999)}",
            "age": str(rnd.randint(27, 60)), "sex": rnd.choice(["M", "F"]), "height_cm": str(h), "weight_kg": str(w),
            "bp": f"{rnd.randint(104, 162)}/{rnd.randint(68, 102)}", "pulse": str(rnd.randint(62, 96)),
            "spo2": str(rnd.randint(96, 99)), "bmi": str(round(w / (h / 100) ** 2)),
            "cvs": rnd.choice(["NAD", "N.A.D", "N A D"]), "ecg": rnd.choice(["N", "Normal"]),
            "respiratory": "NAD", "remarks": rnd.choice(NOTES), "signature_present": True,
        }
        if i % 5 == 2:
            v["weight_kg"] = str(w + 41)
        if i % 6 == 4:
            v["pulse"] = ""
        if i == 8:
            v["name"] = "Su?il Rao"
        if i == 10:
            v["bp"] = "1?0/90"
        rows.append(v)
    return rows


if __name__ == "__main__":
    out = os.path.join(HERE, "samples")
    os.makedirs(out, exist_ok=True)
    samples = build_samples()
    for i, v in enumerate(samples):
        make_form(v, seed=100 + i).save(os.path.join(out, f"form_{i + 1:02d}.png"))
    with open(os.path.join(out, "truth.json"), "w", encoding="utf-8") as f:
        json.dump(samples, f, indent=1)
    print(f"wrote {len(samples)} forms to {out}")
