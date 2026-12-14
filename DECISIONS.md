# Engineering decisions

## M08-R — Opt-in local inference

Mock remains the default. Real mode verifies exact Ollama identities against a local registry. Keep routing, validation and execution independent and record real metrics separately from simulated activity. Escalation stays opt-in and bounded to two attempts. See [M08-R](docs/modules/M08-R.md) for configuration and operating limits.
