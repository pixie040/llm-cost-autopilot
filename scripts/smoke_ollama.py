"""Probe local Ollama with a fixed prompt via python -m scripts.smoke_ollama."""

import argparse
import json
from time import perf_counter
from typing import Any, Literal, NotRequired, TypedDict

import httpx
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.llm import (
    InferenceError,
    InferenceTimeout,
    InsufficientMemory,
    MalformedResponse,
    ModelUnavailable,
)
from app.schemas import ModelResponse

SMOKE_PROMPT = "Explain the difference between a process and a thread with an example."
KEEP_ALIVE = 0


class SmokeEntry(TypedDict):
    requested_model: str
    status: Literal["success", "failure"]
    result: NotRequired[dict[str, Any]]
    ollama_timings_ms: NotRequired[dict[str, float | None]]
    error: NotRequired[str]


class SmokeReport(TypedDict):
    source: Literal["ollama_http"]
    prompt: str
    results: list[SmokeEntry]
    settings: dict[str, Any]
    available_models: NotRequired[list[str]]
    discovery_error: NotRequired[str]


def request_json(
    client: httpx.Client, method: str, path: str, *, payload: dict[str, Any] | None = None
) -> dict[str, Any]:
    try:
        response = client.request(method, path, json=payload)
        response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise InferenceTimeout(f"Ollama timed out on {path}") from exc
    except httpx.HTTPStatusError as exc:
        if path == "/api/generate" and exc.response.status_code == 404:
            raise ModelUnavailable("Ollama could not find the requested model") from exc
        if path == "/api/generate" and exc.response.status_code >= 400:
            detail = exc.response.text.lower()
            if "out of memory" in detail or (
                "memory" in detail and any(word in detail for word in ("require", "insufficient", "allocat"))
            ):
                raise InsufficientMemory(
                    "Ollama reported insufficient memory. Free RAM or use a smaller model."
                ) from exc
        raise InferenceError(f"Ollama returned HTTP {exc.response.status_code} on {path}") from exc
    except httpx.RequestError as exc:
        raise InferenceError(f"Could not communicate with Ollama on {path}") from exc

    try:
        data = response.json()
    except ValueError as exc:
        raise MalformedResponse(f"Ollama returned invalid JSON on {path}") from exc
    if not isinstance(data, dict):
        raise MalformedResponse(f"Ollama returned a non-object on {path}")
    return data


def list_models(client: httpx.Client) -> list[str]:
    models = request_json(client, "GET", "/api/tags").get("models")
    if not isinstance(models, list):
        raise MalformedResponse("Ollama model list is missing or invalid")

    names = []
    for model in models:
        name = model.get("name") if isinstance(model, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise MalformedResponse("Ollama model list contains an invalid name")
        names.append(name)
    return names


def generate(
    client: httpx.Client, prompt: str, model: str, options: dict[str, int | float]
) -> tuple[ModelResponse, dict[str, float | None]]:
    started = perf_counter()
    data = request_json(
        client,
        "POST",
        "/api/generate",
        payload={
            "model": model,
            "prompt": prompt,
            "stream": False,
            "keep_alive": KEEP_ALIVE,
            "options": options,
        },
    )
    latency_ms = (perf_counter() - started) * 1000
    if data.get("done") is not True:
        raise MalformedResponse("Ollama did not return a completed generation")
    try:
        result = ModelResponse(
            model=data["model"],
            response=data["response"],
            input_tokens=data.get("prompt_eval_count"),
            output_tokens=data.get("eval_count"),
            latency_ms=latency_ms,
        )
    except (KeyError, ValidationError) as exc:
        raise MalformedResponse("Ollama returned invalid generation fields") from exc
    if not result.response.strip():
        raise MalformedResponse("Ollama returned a blank generation")
    timings = {}
    for field in ("load_duration", "prompt_eval_duration", "eval_duration", "total_duration"):
        duration = data.get(field)
        if duration is not None and (type(duration) is not int or duration < 0):
            raise MalformedResponse(f"Ollama returned invalid {field}")
        timings[field] = duration / 1_000_000 if duration is not None else None
    return result, timings


def probe_models(client: httpx.Client, models: list[str], settings: Settings) -> SmokeReport:
    options: dict[str, int | float] = {
        "num_gpu": 0,
        "num_ctx": settings.ollama_context_tokens,
        "num_predict": settings.ollama_max_generated_tokens,
        "temperature": settings.ollama_temperature,
    }
    results: list[SmokeEntry] = []
    report: SmokeReport = {
        "source": "ollama_http",
        "prompt": SMOKE_PROMPT,
        "results": results,
        "settings": {
            "options": options,
            "keep_alive": KEEP_ALIVE,
            "max_concurrent_requests": 1,
            "timeout_seconds": settings.ollama_timeout_seconds,
        },
    }
    try:
        available = list_models(client)
    except InferenceError as exc:
        report["discovery_error"] = str(exc)
        report["results"] = [
            {"requested_model": model, "status": "failure", "error": str(exc)}
            for model in models
        ]
        return report

    report["available_models"] = available
    for index, model in enumerate(models):
        try:
            installed_tag = model
            if model not in available and ":" not in model.rsplit("/", 1)[-1]:
                installed_tag = f"{model}:latest"
            if installed_tag not in available:
                raise ModelUnavailable(f"Model {model!r} is not installed. Run: ollama pull {model}")
            result, timings = generate(client, SMOKE_PROMPT, installed_tag, options)
            if result.simulated:
                raise InferenceError("Simulated output cannot enter a real Ollama report")
            results.append(
                {
                    "requested_model": model,
                    "status": "success",
                    "result": result.model_dump(mode="json"),
                    "ollama_timings_ms": timings,
                }
            )
        except InferenceError as exc:
            results.append({"requested_model": model, "status": "failure", "error": str(exc)})
            if isinstance(exc, InferenceTimeout):
                results.extend(
                    {
                        "requested_model": pending,
                        "status": "failure",
                        "error": "Skipped after an earlier timeout because Ollama may still be busy",
                    }
                    for pending in models[index + 1 :]
                )
                break
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="append", help="Override model selection (repeatable)")
    args = parser.parse_args(argv)
    try:
        settings = get_settings()
    except ValidationError as exc:
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        parser.error(f"Invalid Ollama settings: {fields}")

    models = args.model or [settings.ollama_small_model, settings.ollama_strong_model]
    with httpx.Client(
        base_url=str(settings.ollama_base_url),
        timeout=settings.ollama_timeout_seconds,
        trust_env=False,
    ) as client:
        report = probe_models(client, models, settings)
    print(json.dumps(report, indent=2))
    return int(any(entry["status"] == "failure" for entry in report["results"]))


if __name__ == "__main__":
    raise SystemExit(main())
