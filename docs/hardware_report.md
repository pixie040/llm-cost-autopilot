# Day 1 hardware and Ollama report

## Host and inference settings

- Windows x64, Intel Core i3-1125G4 with four physical cores and eight logical processors, and Intel UHD integrated graphics with no dedicated GPU.
- Windows reports 8,215,105,536 bytes of physical RAM (7.65 GiB).
- Ollama 0.40.19 serves the smoke probe on loopback at `127.0.0.1:11434`.
- The default pair is `qwen2.5:0.5b` and `qwen2.5:1.5b`. The probe sends `num_gpu=0`, a 2,048-token context, a 256-token generation cap, temperature zero, and `keep_alive=0`. HTTPX uses a 180-second timeout. The probe sends one request at a time.
- Unloading after each request keeps model memory available to Windows and other programs, while repeated requests pay model-load latency. A longer keep-alive can improve warm latency and increases model memory residency. Keep these settings until repeated measurements justify a change. [Ollama generation options and timings](https://docs.ollama.com/api/generate) · [Ollama concurrency and residency](https://docs.ollama.com/faq)

## Amended CPU smoke results

Both models use this prompt:

> Explain the difference between a process and a thread with an example.

- **`qwen2.5:0.5b` succeeded.** It used 43 input tokens and reached the 256-output-token cap. Wall time was 16,062.50 ms, with 4,501.30 ms server load, 324.20 ms prompt evaluation and 11,065.98 ms generated-token evaluation. Ollama reported 0 bytes of VRAM while it ran. The response was repetitive and cut off before the requested example. The model fits the tested CPU workload, but this answer would fail a rubric requiring a complete example. Raw capture is `smoke-results-cpu-0.5b.json`.
- **`qwen2.5:1.5b` succeeded.** It used 43 input tokens and reached the 256-output-token cap. Wall time was 27,642.01 ms, with 7,290.63 ms server load, 725.51 ms prompt evaluation and 18,986.56 ms generated-token evaluation. Ollama reported 0 bytes of VRAM while it ran. The response explained process memory and thread scheduling more clearly, then cut off before finishing the thread example. The model fits this sequential CPU workload. More prompts are needed to evaluate answer quality. Raw capture is `smoke-results-cpu-1.5b.json`.

Both answers were incomplete at the 256-token cap. The Day 1 probe records counts and transport success. Extraction of the server's termination reason and programmatic truncation detection are requirements for the Day 2 production adapter. The server reported an empty running-model list after both calls, consistent with `keep_alive=0`. Earlier Gemma and Qwen captures used pre-amendment settings and are retained locally as historical results. Unit tests use fixtures.

The final review reran the reviewed CLI with both tags in a single sequential invocation. The 0.5B run took 15,836.65 ms wall time, with 2,714.33 ms for load and 12,802.12 ms for generated-token evaluation. The 1.5B run took 30,293.59 ms wall time, with 6,153.48 ms for load and 23,347.76 ms for generated-token evaluation. Each recorded 43 input and 256 output tokens. Both answers ended unfinished again, and the running-model list was empty after the command. The local `smoke-results-final-review.json` capture is Git-ignored.

## Memory observations

A separate sequential repeat sampled available physical RAM in Windows and queried Ollama's loaded-model size during generation. The loaded-model size is Ollama's reported footprint. Available RAM is system-wide and includes activity elsewhere on the laptop. [Ollama running-model endpoint](https://docs.ollama.com/api/ps)

- **`qwen2.5:0.5b`** reported 437.5 MiB loaded and zero VRAM. Windows started at 653.7 MiB free and reached a sampled minimum of 505.4 MiB.
- **`qwen2.5:1.5b`** reported 1,060.8 MiB loaded and zero VRAM. Windows started at 1,323.8 MiB free and reached a sampled minimum of 426.2 MiB.

Both memory-sampling runs completed successfully. The 0.5B tag has the smaller loaded footprint. The 1.5B tag ran with limited system headroom, so continue to run the two tags sequentially. The tests did not establish a memory floor for either model.

## Run locally

In a separate PowerShell terminal, start Ollama with the following environment if it is inactive. For an already-running server, apply new server environment values at its next restart.

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_NO_CLOUD = '1'
$env:OLLAMA_NUM_PARALLEL = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '1'
ollama serve
```

From the repository root in another terminal:

```powershell
$env:OLLAMA_BASE_URL = 'http://127.0.0.1:11434'
Invoke-RestMethod "$env:OLLAMA_BASE_URL/api/tags"
ollama pull qwen2.5:0.5b
ollama pull qwen2.5:1.5b
ollama list
.\.venv\Scripts\python.exe -m scripts.smoke_ollama > smoke-results-cpu.json
$LASTEXITCODE
```

Exit code 0 means both requests returned valid Ollama responses. Exit code 1 means at least one failed and the JSON records which one. A generation timeout skips later requests because the server may still be working. Free system memory or select a smaller tag if Ollama reports a load or allocation failure.

For per-model RAM observations, run one tag at a time using `--model`. In another terminal, sample the total Ollama process working set and the running model placement during the request:

```powershell
(Get-Process -Name 'ollama*' | Measure-Object WorkingSet64 -Sum).Sum / 1MB
(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024
Invoke-RestMethod "$env:OLLAMA_BASE_URL/api/ps"
ollama ps
```

Process working sets are sampled resident memory and can double-count shared pages. Windows free RAM includes activity from other processes. Keep these separate from model download size and Ollama's server-side timings. `qwen2.5:3b` is optional pending its own hardware test.
