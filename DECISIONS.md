# Engineering decisions

## M08-R — Opt-in local inference

Mock remains the default. Real mode verifies exact Ollama identities against a local registry. Keep routing, validation and execution independent and record real metrics separately from simulated activity. Escalation stays opt-in and bounded to two attempts. See [M08-R](docs/modules/M08-R.md) for configuration and operating limits.

## M05-C — Offline grades and human audit

Bind private checker specifications to exact benchmark prompts and grade preserved attempts offline. Keep infrastructure events and inconclusive responses outside binary suitability labels. Retain automatic grades and human decisions in separate fingerprinted records. Use exact rational arithmetic for numeric tolerance and recursive strict JSON rules for structured tasks. See [M05-C](docs/modules/M05-C.md).
