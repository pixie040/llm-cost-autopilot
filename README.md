# LLM Cost Autopilot

LLM Cost Autopilot is a local gateway project for choosing a suitable language model and measuring the result. Day 1 delivers a FastAPI health endpoint, shared data contracts, an Ollama smoke probe and an offline async test client.

## Quick start

From the project root in PowerShell with Python 3.11 installed:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn app.main:app
```

Open [Swagger UI](http://127.0.0.1:8000/docs) or call [the health endpoint](http://127.0.0.1:8000/health). To configure Ollama, copy `.env.example` to `.env` and edit the values. The API and offline tests run independently of Ollama.

The Day 1 smoke probe uses Qwen2.5 0.5B and 1.5B on CPU, one request at a time. A successful status confirms a valid Ollama response. Both models reached the 256-token cap and returned incomplete answers in the final review. The dependency pins are tested on Windows x64 with Python 3.11. See the hardware report for loopback Ollama setup and measurements.

- [Day 1 completion report and full setup commands](docs/progress.md)
- [Hardware and real inference results](docs/hardware_report.md)
- [M00 setup](docs/modules/M00.md)
- [M01 backend](docs/modules/M01.md)
- [M02 Ollama smoke probe](docs/modules/M02.md)
- [M03 mock inference](docs/modules/M03.md)
- [M04 prompt dataset engineering](docs/modules/M04.md)

## Build and review the M04 dataset

**M04-V3 is ready for targeted human spot-checking.** Both AI passes are complete. The labels remain provisional pending human review and explicit export authorization. Start with the [M04 team README](docs/modules/M04/README.md) for the two sheets, reconciliation steps and exact V3 commands. The instructions below describe the original full-human review route.

Run from the project root after completing the quick start.

```powershell
.\.venv\Scripts\python.exe -m scripts.build_dataset build
.\.venv\Scripts\python.exe -m scripts.build_dataset validate
Import-Csv data/prompts_review.csv | Where-Object review_status -eq 'unreviewed' | Select-Object id,task,suggested_tier,prompt
.\.venv\Scripts\python.exe -m pytest -q tests/test_dataset.py tests/test_dataset_quality.py
.\.venv\Scripts\python.exe -m pytest -q
```

The build reads the authored candidates in `data/prompts.csv` and writes the seed snapshot and quality report. It creates the review CSV if absent and preserves existing reviewer edits. After editing the review CSV, run `validate` to preview updated counts or `build` to save them in `reports/dataset_quality.json`. Once a separately sourced benchmark exists, pass its CSV using `validate --evaluation <path>`.

Both reviewers start from separate copies of `data/prompts_calibration.csv`. It contains 26 blind calibration prompts and 13 blind double-review prompts. Reconcile decisions into `data/prompts_review.csv` by ID. Follow the [labeling and review guide](docs/labeling.md).

After all records are resolved and grouping is checked, export to a new path and save the returned manifest with the review files.

```powershell
.\.venv\Scripts\python.exe -m scripts.build_dataset validate
$manifest = .\.venv\Scripts\python.exe -m scripts.build_dataset export-approved --output data/prompts_approved.csv
if ($LASTEXITCODE -eq 0) { $manifest | Set-Content -Encoding utf8 data/prompts_approved_manifest.json }
```

The export rejects pending reviews and excludes rows explicitly marked `excluded`. It requires a new output path. All current labels are synthetic suggestions pending human review. See the [dataset change log](docs/dataset_changelog.md) for fingerprints and the before-and-after results.
