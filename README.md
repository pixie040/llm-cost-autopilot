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
