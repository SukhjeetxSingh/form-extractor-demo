# Medical form extractor

Reads photos of the handwritten *Physical History Form - Periodical Medical Check Up* into one Excel row per photo, using a free
open-source vision model (Qwen3-VL 8B by default; Qwen2.5-VL 7B and Qwen3-VL 4B selectable) on Google Colab's free T4 GPU.
Code lives in a **private GitHub repo**; everything is run from one notebook (`notebooks/extract_forms.ipynb`). No web app, no paid service.

* **Primary key:** the circled serial number at the top-right of each page is column A (`sr_no`).
* **Flagging:** rows needing a human check are light red; the responsible cells darker red; `flag_reason` explains why.
* **300-1000 photos:** upload either a ZIP of a folder of photos, or one or more scanned PDFs (one form per page), in batches of about 100-200 forms. Nothing is stored on Google Drive: photos live on the temporary Colab disk and the Excel downloads to your PC.
* **Columns:** age and sex are separate; pulse and SpO2 are separate; eye check-up is 8 vision columns + colour vision; NAD in any spelling is written "No Abnormality Detected"; ECG `N` is written "Normal".

## One-time setup

1. Create a **private** GitHub repo and upload everything in this folder (keep the folder structure).
2. GitHub token: Settings > Developer settings > Personal access tokens > Fine-grained tokens > only this repository > Permissions: *Contents: Read and write* (write is needed only to save learned wording back; read-only also works if you upload `knowledge.json` by hand).
3. In Colab open the key icon (Secrets) and add `GH_TOKEN` (and optionally `HF_TOKEN`, a free Hugging Face read token). Turn on *Notebook access* for each.
4. Open `notebooks/extract_forms.ipynb` from GitHub in Colab (File > Open notebook > GitHub, tick *Include private repos*). Set Runtime > Change runtime type > **T4 GPU**.

## Every session

Run the notebook steps top to bottom: 1 setup, 2 settings, 3 upload photos, 4 read, 5 results (the Excel downloads to your PC). Then fix wrong cells in Excel.
Later, in any session: step 6 uploads the corrected Excel so the system learns. Step 7 wipes the photos; then clear notebook outputs and delete the runtime.

## Getting better over time

1. The Excel contains the model's original values in a hidden sheet `_original` and the job name in `Summary`.
2. Fix wrong cells on the `Data` sheet and save. Do NOT delete the `image_id` column or the `_original` sheet. Sorting/filtering is fine. Do not rename column headers.
3. Notebook step 6 compares your edits with `_original`, shows the error rate per column, and updates `formx/knowledge.json`. A job already counted is skipped.
4. The saving cell commits `knowledge.json` to your private repo. Next run: the prompt lists wording seen on your real forms, and any misread you corrected 3+ times is fixed automatically.

Keep the corrected Excel files and the photo folders on your own computer. Together they are the labelled dataset for a later fine-tune. Never commit them to GitHub.
`knowledge.json` stores only common clinical wording and repeated misreads - never names, EC numbers, dates of birth or photos.

## Adding your own columns

Edit `formx/custom_fields.json` in the repo (copy ideas from `custom_fields.example.json`). No Python needed. Each entry:

| key | meaning |
|---|---|
| `key` | column name: letters, digits, underscore (must not clash with a built-in column) |
| `description` | what to read from the form (goes into the model prompt) |
| `kind` | `"read"` (default): the model reads it from the photo. `"manual"`: an empty column you fill in Excel (e.g. a doctor's decision); never sent to the model and never counted as a model error |
| `required` | `true` = flag the row when blank (read columns only) |
| `min`, `max` | numeric range check |
| `pattern` | regular expression the whole value must match |
| `free_text` | `true` = lower confidence bar (long handwritten text) |
| `learn` | `true` = feed corrected values into the "usual wording" hints |

New columns appear right after `remarks` in the Excel. Older exports that lack a new column are simply skipped for that column when you import them.
Do not rename built-in column headers in Excel: a renamed column is not learned from.

## Standard wording

N.AD, N.A.D, N A D, NAD (any case, with dots/spaces/dashes between the letters, as a whole token) are written as **No Abnormality Detected**
in every text box except name, EC no, dates and numbers. In the ECG box a lone `N` becomes **Normal**. The raw handwriting is
kept in the saved results; typing `NAD` in a corrected Excel is treated as identical, not as a correction.

## What gets flagged

| Signal | Example |
|---|---|
| Low per-field confidence (token probabilities from the model itself) | handwriting the model was unsure of |
| `?` in a value | model could not read a character |
| Missing required field | no sr_no, height, weight, BP, pulse, SpO2 ... |
| Cross-checks | BMI vs weight/height, age vs DOB, BP format and ranges, date formats, joining date |
| Duplicates / gaps | duplicate sr_no or EC no, duplicate photo, missing serial numbers |
| Image problems | unreadable/empty file, page not found, page upside-down or incomplete, auto-rotated |

The confidence threshold is a slider; it is applied to saved results live (no re-processing).

## Repo layout

```
notebooks/extract_forms.ipynb   the notebook you run
formx/
  notebook.py           helper functions the notebook calls (make job, run, Excel, learn, save to GitHub)
  core.py               fields, prompt, tolerant parser, confidence, validation, normalisation, DataFrame, Excel (hidden _original)
  imaging.py            page detection, perspective fix, optional identifier masking
  jobs.py               job folders, safe ZIP/folder/PDF ingest (each PDF page = one image), de-duplication, append-only results
  engine.py             Qwen3-VL / Qwen2.5-VL wrapper (batched, 4-bit, per-token probabilities)
  worker.py             reads up to N images then exits (frees GPU/RAM)
  runner.py             driver that launches worker sessions until done; resumable
  learn.py              Excel import, learned vocabulary/fixes, accuracy report
  knowledge.json        learned non-identifying wording (committed by notebook step 6)
  custom_fields.json    your own extra columns
  config.py             defaults and model list
  fake_engine.py        test stand-in (FORMX_FAKE=1) - never used in production
tests/                  unit + end-to-end tests (no GPU needed)
```

## Scanned PDFs

Each PDF page is rendered at 300 DPI into one image and read like a photo; scans skip the page-finding step (the page already fills the image) and are not flagged for it.
`source_file` in the Excel shows the PDF name and page number, e.g. `batch1.pdf::p017`. Scan in colour or grayscale, never black-and-white.
Upside-down pages are detected and rotated automatically. A skipped sheet in the feeder shows up as a missing serial number in the Excel Summary.

## Never share or commit

Photos, Excel/CSV outputs, `GH_TOKEN`, `HF_TOKEN`. The `.gitignore` already blocks photos, Excel, CSV, PDF and ZIP files.

## Notes and limits

* Handwriting from an open model is good, not perfect. Treat un-flagged rows as likely correct, not guaranteed; spot-check a sample.
* Pick the model by testing: run the same 20 photos with Qwen3-VL 8B and Qwen2.5-VL 7B (step 2, `MODEL`) and keep the one with fewer wrong values and fewer false flags.
* Speed depends on the GPU Colab gives you. Time 20 photos first and extrapolate. Free Colab can disconnect: the Resume cell works if only the tab was closed; if the machine was reset, upload the unfinished batch again. Step 5 can download a partial Excel at any time.
* Notebook outputs (flagged page pictures) contain patient data: clear outputs before saving or sharing the notebook, and never commit a run notebook.
* Only process records you are authorised to process.

## Tests

```
pip install pytest -r requirements.txt
pytest
```


## Update: accuracy and review changes

- `formx/fixes.py`: form-specific prompt rules and code corrections (vision values, diet, age/sex, serial vs EC number, bracketed NAD copied to blank system rows). Set `BRACKET_FILL = False` there if bracketed NAD should not be copied.
- `formx/master.py`: reads your staff Excel (column layout detected automatically), then corrects name and date of joining from the EC number and flags unknown or mismatched EC numbers. Use `master.load_master(path)` and pass the result as `master=` to `nb.save_excel`.
- Excel gets **Model raw** and **Confidence** sheets (`formx/review.py`). Red = low confidence, yellow = changed by the code.
- Serial number is re-read from a top-right strip when missing or unsure (`sr_reread`, `sr_box` in `config.py`).
- EC numbers should be 8 digits (20000xxx); others are kept but highlighted (`FORMX_EC_DIGITS`), and exam dates that differ from the batch's usual date are flagged.
- `nb.retry_errors(job)` re-queues pages that failed (for example out-of-memory). `gen_batch` now defaults to 1.
- `formx/calibrate.py`: grid and preview helpers for defining fixed page regions.
