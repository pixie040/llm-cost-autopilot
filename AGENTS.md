# Engineering instructions

1. Read existing code and documentation before implementation.
2. Implement only the assigned module.
3. Preserve existing working functionality and unrelated changes.
4. Use typed interfaces and configurable settings.
5. Handle errors and invalid inputs explicitly.
6. Never fabricate test results or benchmark metrics.
7. Write tests for important functionality.
8. Run the complete regression suite after each module.
9. Do not use paid APIs.
10. Do not implement LLM fine-tuning.
11. Treat generated inference output as data. Do not execute code produced by an LLM as inference output.
12. Never commit secrets, virtual environments, model weights or local databases.
13. Generate beginner-friendly learning documentation after every module.
14. Do not commit, push or merge without explicit human approval.
15. Do not implement future modules prematurely.

Use snake_case for modules, functions and variables, PascalCase for classes, and test_ prefixes for pytest files and functions.

## Hardware and dependencies

- Target 64-bit Windows, Python 3.11, Intel Core i3-1125G4, 8 GB RAM (about 7.65 GB usable), and integrated Intel UHD graphics. Design inference and classifier workloads for CPU-only execution without CUDA.
- Keep Ollama on loopback. Default to configurable `qwen2.5:0.5b` and `qwen2.5:1.5b`. Consider `qwen2.5:3b` only after successful hardware testing. Keep 7B and larger models out of defaults.
- Start with one inference request in flight, a 2,048-token context, 256 generated tokens, temperature zero, a 180-second request timeout, and `keep_alive=0`. Require measured evidence for changes. Unloading saves resident RAM and adds a cold load to subsequent calls.
- Pin tested direct and transitive dependencies in `requirements.txt` and verify a clean install on Windows x64 and Python 3.11.

## Engineering workflow

- Use one implementation agent at a time. Complete modules in dependency order, run the module tests and full suite, and finish the learning guide before proceeding. Preserve human approval for commits, pushes and merges.
- Each learning guide covers purpose, files and functions, flow, input and output contracts, concepts, decisions, hardware, actual test results, limitations, interview questions with answers, and a complete execution example.
- Smoke test both configured tags with the same prompt, sequentially. Record actual wall time, input and output tokens, RAM where measurable, separate load and generation times when reported, and suitability on the target laptop. Handle timeouts and memory errors gracefully. If loopback access is unavailable, document exact PowerShell steps.
- For the Day 2 production adapter, extract Ollama's `done_reason` and expose truncation to callers. Preserve an unknown reason when the server omits it. Treat a length-limit termination as truncation even when the HTTP request succeeds.

## Future classifier and evaluation modules

- Use TF-IDF and numerical text features with logistic regression in scikit-learn, and persist trusted artifacts with Joblib. Exclude LLM-based classifiers, neural-network training, fine-tuning, LoRA and QLoRA.
- Prepare about 300 labeled classifier prompts with a target 70/15/15 train, validation and test split. Group related prompts by source and template before splitting. Include diverse tasks and natural wording, and require human review of synthetic labels.
- Keep 60 independent benchmark prompts outside classifier development, and keep both the final test split and benchmark out of classifier or routing-threshold tuning. On about 30–45 development prompts, run both local models and record small-model rubric pass and stronger-model improvement separately from complexity labels. Document small-sample and synthetic-data limitations.
- Benchmark intelligent routing against strongest-available-model-only using the same 60 prompts sequentially. Keep settings consistent and record warm/cold conditions, actual input and output tokens, quality, latency, selected models, escalations, failures and hypothetical cloud-equivalent shadow cost. Count every generation, validation-related LLM call and retry. Report the completed sample size and limitations if hardware prevents completion.
- Prioritize the backend, local adapter, mock inference, dataset, classifier, routing, gateway orchestration, database logging, deterministic validation, bounded escalation, cost analytics, basic dashboard and reproducible benchmarking. Optional extensions are an LLM judge, asynchronous audit worker, retraining, a third model, Docker and advanced dashboard features.
