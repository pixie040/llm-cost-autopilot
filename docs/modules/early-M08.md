# Early M08 gateway lab

Use POST /gateway to see a validated prompt travel through the real M05 classifier and a simulated generator on CPU. Swagger UI at /docs shows the request schema, success fields and error codes. /openapi.json provides the machine-readable contract.

## Start on Windows

From the repository root, set up the pinned Python environment. The artifact requires the Python and package versions recorded in its manifest (the reviewed artifact used Python 3.11.17).

```powershell
py -3.11 -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements.txt
& $py -m pytest -q tests/test_gateway.py
& $py -m pytest -q
```

A fresh checkout contains the code and frozen split. Git ignores the trained Joblib and its matching manifest. Point the gateway to a trusted directory containing both classifier.joblib and manifest.json. On the project laptop with the reviewed M05 worktree:

```powershell
$env:GATEWAY_CLASSIFIER_DIR = "$HOME\Desktop\llm-cost-autopilot-m05\models\m05"
$env:GATEWAY_MEDIUM_CANDIDATE = 'strong'
& $py -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On another machine, use your team's trusted artifact pair or place it under models/m05, the default directory. The M05 guide documents reproduction with the existing split and fresh output paths. No training step is part of gateway startup. The loader checks the artifact hash, package versions and manifest compatibility before deserializing. Only use files from a trusted source. The artifact is cached per process after the first successful load. Restart after replacing files or changing configuration.

In a second PowerShell window:

```powershell
$body = @{prompt='Name a color for a painted garden gate.'} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/gateway -ContentType application/json -Body $body
```

## A request from validation to response

```mermaid
flowchart LR
    A[POST /gateway] --> B[PromptRequest]
    B --> C[RoutingPolicy.route]
    C --> D[M05 predicts tier and confidence]
    D --> E[Experimental candidate selection]
    E --> F[MockLLMClient.generate]
    F --> G[GatewayResponse]
```

FastAPI parses the JSON. PromptRequest accepts a nonblank string of at most 8,000 characters. The handler asks its injected policy for a decision in a worker thread. The experimental policy calls M05 and maps simple to the smaller candidate and complex to the stronger candidate. Medium defaults to strong. Set GATEWAY_MEDIUM_CANDIDATE to small to demonstrate the alternative. Model names are mock targets and require no Ollama installation.

The handler passes the original prompt to the asynchronous mock client, adds a UUID, and returns validated JSON. Processing latency includes routing, first-use artifact loading when applicable, and mock generation. It excludes network transit and response serialization.

## Observed HTTP example

The live request above returned HTTP 200 with this body:

```json
{
  "request_id": "63150261-204e-42a5-a79d-a7c74187e33e",
  "predicted_complexity": "simple",
  "classifier_confidence": 0.8006880657049407,
  "selected_model": "qwen2.5:1.5b-instruct",
  "routing_reason": "Experimental, unvalidated policy. Simple complexity selects the smaller candidate.",
  "routing_policy_version": "experimental-complexity-v1",
  "generated_response": "[SIMULATED] Sample response for: Name a color for a painted garden gate.",
  "processing_latency_ms": 74.57929998054169,
  "simulated": true
}
```

A second request asking for a greenhouse watering experiment with controls and confounders returned complex, confidence 0.940577, and qwen2.5:3b-instruct in 3.934 ms. Both calls used mock inference. These individual observations include different cache conditions. The whitespace-only request returned 422. Health and Swagger both returned 200.

## Files and checks

- app/main.py registers the router alongside the existing health endpoint.
- app/config.py adds the classifier directory and medium-candidate settings, independent of Ollama settings.
- app/gateway.py defines the response contract, policy protocol, experimental implementation, and error mapping. Missing classifier or candidate returns 503, simulated timeout returns 504, and other mock inference failures return 502.
- tests/test_gateway.py exercises the FastAPI lifecycle, invalid inputs, all tier mappings, medium overrides, policy substitution and error paths. The focused run passed 14 tests. The complete suite passed 144, up from the merged baseline of 130.

## Design questions

**What does confidence describe?** M05 estimates the probability of its predicted complexity class. Its recorded validation accuracy was 68.29%. This experiment provides no estimate of either candidate's answer quality or cost savings.

**How would a suitability predictor fit?** Implement RoutingPolicy.route and supply it through get_policy. It receives the prompt and controls candidate selection independently of the HTTP handler and inference client. The current response explicitly promises complexity evidence. A later policy can retain M05 for those fields or introduce a versioned schema for suitability scores. The paired capability pilot is pending.

**What hardware does the demo exercise?** CPU classifier inference and an in-process mock. There is no model loading by Ollama, token generation, or measurement of LLM memory. The handler performs one generation per successful request.
