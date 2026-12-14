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

**M04-V3 is frozen and merged through PR #2.** The authorized dataset contains 272 prompts with per-label provenance. [Training CSV](data/prompts_training_ai_assisted.csv) · [Manifest](data/prompts_training_ai_assisted_manifest.json) · [Freeze verification](reports/m04_freeze_verification.md) · [M04 team README](docs/modules/M04/README.md)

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

This strict export checks every row of the full-human review CSV, rejects pending reviews and excludes rows explicitly marked `excluded`. It requires a new output path. The V3 AI-assisted freeze uses the separate export documented in the [M04 team README](docs/modules/M04/README.md).


## M05 complexity classifier

The offline classifier compares majority and length baselines with two TF-IDF logistic regression pipelines. It predicts rubric complexity, with an estimated class probability and a version. The final test partition is reserved.

From the project root after the quick start:

```powershell
.\.venv\Scripts\python.exe -m app.classifier.train
.\.venv\Scripts\python.exe -m app.classifier.predict --prompt "Explain binary search with an example."
```

Training reuses the verified split and refuses to replace an existing model or validation report. It needs no Ollama service. Use Joblib only for trusted locally generated artifacts. [Learning guide](docs/modules/M05.md) · [Frozen split](reports/classifier_split.json) · [Validation report](reports/classifier_validation.json)

## Paired capability benchmark

Run two installed Ollama models sequentially and export anonymous grading sheets with the [M05-P benchmark guide](docs/modules/M05-P.md).

## Early M08 mock gateway

Use [the gateway learning guide](docs/modules/early-M08.md) to start FastAPI, configure the trusted classifier artifact, and try POST /gateway in Swagger. The experimental policy routes by predicted complexity and always uses mock inference.

## M09 gateway persistence

The mock gateway records request and attempt metadata in local SQLite. Prompt and response storage are disabled by default. See the [M09 learning guide](docs/modules/M09.md) for configuration, database inspection, and tests.

## M10 deterministic answer validation

An optional gateway answer contract checks exact text or JSON object structure. See the [M10 learning guide](docs/modules/M10.md) for examples, outcome meanings and schema migration.

## M11 bounded mock escalation

The gateway can opt into one experimental escalation after an eligible deterministic validation failure. See the [M11 learning guide](docs/modules/M11.md) for setup, outcomes and SQLite migration.

## M12 request history

Browse recent gateway requests and inspect their attempts through read-only endpoints. See the [M12 learning guide](docs/modules/M12.md) for query parameters, privacy boundaries and examples.

## M13 user feedback

Rate the answer returned for a gateway request through the local feedback API. See the [M13 learning guide](docs/modules/M13.md) for setup, attribution, migration and comment privacy.

## M14 gateway analytics

Read aggregate request, model, time-series and hypothetical cost metrics from local SQLite. See the [M14 learning guide](docs/modules/M14.md) for metric definitions, filters and missing-data behavior.

## M15 Streamlit dashboard

Start the two local services from separate PowerShell windows after the quick start. In the backend window, set GATEWAY_CLASSIFIER_DIR to a trusted classifier directory before startup if you want to submit prompts.

~~~powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
~~~

~~~powershell
$env:DASHBOARD_API_BASE_URL = 'http://127.0.0.1:8000'
.\.venv\Scripts\python.exe -m streamlit run dashboard/streamlit_app.py --server.address 127.0.0.1 --server.port 8501
~~~

Open http://127.0.0.1:8501. See the [M15 learning guide](docs/modules/M15.md) for the walkthrough, contract details and test commands.

## Real Ollama gateway

The gateway defaults to mock inference. See [M08-R](docs/modules/M08-R.md) for the opt-in local Ollama registry, Windows startup commands, and available metrics.
