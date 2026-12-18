
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULTS = {
    "model": "Qwen/Qwen3-VL-8B-Instruct",
    "quant": "4bit",
    "batch_images": 100,
    "gen_batch": 1,
    "max_new_tokens": 1100,
    "mask_enabled": False,
    "mask_boxes": {"identifiers": [0.20, 0.14, 0.625, 0.265]},
    "mask_skip_fields": ["name", "ec_no", "exam_date", "dob"],
    "fallback_full_image": False,
    "autosave_dir": None,       # if set, the Excel is rewritten here while the forms are being read
    "autosave_seconds": 15,     # at most one rewrite per this many seconds (0 = after every page)
    "master_path": None,        # staff list used by the autosave
    "threshold": 0.85,
    "default_exam_date": None,
    "gpus": 1,                  # readers run at the same time, one per GPU (Kaggle T4 x2: 2)
    "sort_by": "source",        # Excel rows: "source" = files and pages in the order they were read, "serial" = by serial number
    "file_order": [],           # file names to read first, in this order (others follow in natural order)
    "sr_reread": "auto",  # re-read the serial number from a top-right crop: "auto" (when missing/unsure), "always", "off"
    "sr_box": [0.50, 0.0, 1.0, 0.14],
}

MODELS = {
    "Qwen3-VL 8B (newer, default)": "Qwen/Qwen3-VL-8B-Instruct",
    "Qwen2.5-VL 7B (older, widely used on Colab T4)": "Qwen/Qwen2.5-VL-7B-Instruct",
    "Qwen3-VL 4B (faster, less accurate)": "Qwen/Qwen3-VL-4B-Instruct",
}


def work_root():
    p = os.environ.get("WORK_DIR") or os.path.join(ROOT, "work")
    os.makedirs(p, exist_ok=True)
    return p
