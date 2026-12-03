# Day 1 completion report

LLM Cost Autopilot will accept a prompt, classify its complexity, route it to a local model, validate the answer and record inference measurements. Day 1 delivers the gateway entry point and component contracts. It also establishes a real HTTP probe and a deterministic client for offline development.

## Modules and suggested commits

- **M00 complete.** Added `.env.example`, `.gitignore`, `AGENTS.md`, `README.md`, `requirements.txt`, `pyproject.toml` and the progress report. The workspace had no existing source or tests. Python 3.11.17 and dependencies were installed into an ignored local environment. Suggested commit message `chore: initialize project foundation and engineering instructions`.
- **M01 complete.** Added `app/__init__.py`, `app/config.py`, `app/main.py`, all six `app/schemas/` files, and the health and schema tests. The targeted and regression checkpoints each passed 11 tests. A live Uvicorn run returned HTTP 200 from both `/health` and `/docs`. Suggested commit message `feat: implement FastAPI foundation and shared schemas`.
- **M02 implementation complete for Day 1.** Added the shared inference errors, Ollama CLI, smoke tests and hardware report. Both amended Qwen defaults completed sequential CPU inference on the target host. The smoke probe records separate server timings and handles insufficient-memory errors. Both models reached the 256-token cap on the shared prompt. See the [hardware report](hardware_report.md). Suggested commit message `feat: add Ollama HTTP smoke testing`.
- **M03 complete.** Added the mock client, its fixture and scenario tests. Six targeted tests passed, and all 27 tests at that module checkpoint passed without warnings after the API test switched to native HTTPX ASGI transport. Added a subsequent regression check that rejects simulated results at the Ollama reporting boundary. Suggested commit message `feat: implement mock LLM client and testing utilities`.
- **Learning documentation complete.** Added one walkthrough and five interview questions per module. Suggested commit message `docs: add Day 1 implementation and learning documentation`.

## File inventory

```text
llm cost autopilot/
  .env.example
  .gitignore
  AGENTS.md
  README.md
  pyproject.toml
  requirements.txt
  app/
    __init__.py
    config.py
    main.py
    llm/
      __init__.py
      mock_client.py
    schemas/
      __init__.py
      prediction.py
      request.py
      response.py
      routing.py
      validation.py
  docs/
    hardware_report.md
    progress.md
    modules/
      M00.md
      M01.md
      M02.md
      M03.md
  scripts/
    smoke_ollama.py
  tests/
    conftest.py
    test_health.py
    test_mock_client.py
    test_ollama_smoke.py
    test_schemas.py
```

The directory tree shows the intended Git source additions. Local virtual environments, caches and captures are ignored. File responsibilities are documented in [M00 setup](modules/M00.md), [M01 backend](modules/M01.md), [M02 Ollama](modules/M02.md) and [M03 mock inference](modules/M03.md).

## Runtime flows

1. **FastAPI.** Uvicorn loads the application factory's output. FastAPI reads validated settings at startup, serves liveness at `/health` and generates Swagger UI and OpenAPI from the registered route and its schema.
2. **Ollama probe.** The CLI resolves settings and requested models, checks Ollama inventory, sends the common prompt once per available target and validates each completed result. It emits JSON with success or failure per model and returns a nonzero status on any failure.
3. **Mock inference.** A test fixture injects a standalone client. The caller awaits `generate(prompt, model)`. The mock returns a marked `ModelResponse` or raises a scenario-specific inference error. The real smoke report rejects simulated output.

## Final verification

The amended Python 3.11.17 AMD64 verification used a fresh environment synced from `requirements.txt`. All 25 pinned packages installed, and `uv pip check` found them compatible. All 17 focused backend health and smoke tests passed. The full suite ran 31 tests with 31 passed, zero failed and zero skipped. The suite checked API behavior, settings, shared schemas, CPU request options, timing normalization, memory-error handling and mock provenance. The original Day 1 CLI check against an unused loopback port exited 1 with discovery failures for both requested tags.

The final engineering review repeated the clean install and compatibility check for all 25 pins on Windows x64 with Python 3.11.17. The regression suite passed all 33 tests with zero failures and skips. A live Uvicorn check returned HTTP 200 from `/health`, `/docs` and `/openapi.json`. Two new tests cover installed `:latest` aliases and skipping later models after a generation timeout.

The reviewed CLI reran both Qwen tags sequentially on CPU. Both reached the 256-token cap and produced incomplete answers. The [hardware report](hardware_report.md) separates the final review timings from the earlier loaded-model footprint and system RAM samples.

The Git review covered all 29 new source, test and documentation files. Worktree, index and per-file untracked diff whitespace checks passed. A scan for common credential signatures and personal machine identifiers or paths returned zero matches. Raw responses remain in ignored local captures.

## Setup commands

No GitHub remote exists in this workspace yet. Once a maintainer publishes the initial branch, use their actual repository URL in place of the placeholder.

```powershell
git clone --branch feature/day1-foundation https://github.com/OWNER/REPOSITORY.git
Set-Location REPOSITORY
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open [Swagger UI](http://127.0.0.1:8000/docs) or run `Invoke-RestMethod http://127.0.0.1:8000/health` in a second terminal.

With Ollama installed, start it in a separate terminal if it is inactive:

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_NO_CLOUD = '1'
$env:OLLAMA_NUM_PARALLEL = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '1'
ollama serve
```

From the project root, with the configured Ollama address pointing to that server:

```powershell
ollama list
ollama pull qwen2.5:0.5b
ollama pull qwen2.5:1.5b
.\.venv\Scripts\python.exe -m scripts.smoke_ollama
```

For the observed host's memory limits and fallback commands, see the [hardware report](hardware_report.md).

## GitHub handoff

The local repository was initialized with HEAD on `feature/day1-foundation`. The source tree is uncommitted and unstaged. There is no main branch or remote in this empty repository. Review the file inventory and test evidence before creating the initial commit. If the intended GitHub repository already has history, transfer the reviewed changes to a feature branch based on its existing default branch before publishing. After human approval, once the commits exist and the remote is configured, the push command is:

```powershell
git remote add origin https://github.com/OWNER/REPOSITORY.git
git push -u origin feature/day1-foundation
```

## Day 2 and learning checklist

Day 2 will implement the production asynchronous Ollama adapter and configurable model registry. Start from the M01 settings and response contracts and M02 request, normalization and error behavior. Test the async contract using the M03 fixture. Extract Ollama's `done_reason`, preserve unknown reasons for responses without it, and expose truncation to callers when generation stops at its length limit. Both Day 1 model responses hit the 256-token cap and were incomplete, so transport success is insufficient for a quality decision.

The later CPU-only classifier, leakage-aware dataset split, independent benchmark and evaluation requirements are recorded in [AGENTS.md](../AGENTS.md). Day 1 establishes the contracts and hardware baseline for that work.

- Both developers should trace ASGI requests, OpenAPI schema generation and liveness behavior.
- Practice Pydantic validation, environment precedence, enums and missing metric semantics.
- Compare HTTP timeouts, HTTP status errors and malformed upstream JSON.
- Explain how an async interface and dependency injection make independently testable components.
- Read the raw Ollama response and distinguish transport success, measured latency, reported tokens and answer correctness.
