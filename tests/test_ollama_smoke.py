import asyncio
import json

import httpx
import pytest

from app.config import Settings
from app.llm import InferenceError, InferenceTimeout, InsufficientMemory, MalformedResponse, ModelUnavailable
from scripts import smoke_ollama
from scripts.smoke_ollama import SMOKE_PROMPT, generate, list_models, probe_models


@pytest.fixture
def smoke_settings():
    return Settings(
        _env_file=None,
        ollama_context_tokens=2048,
        ollama_max_generated_tokens=256,
        ollama_temperature=0,
        ollama_timeout_seconds=180,
    )


def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://ollama.test")


def test_probe_two_models_with_same_prompt(smoke_settings):
    prompts = []

    def handle(request):
        if request.url.path == "/api/tags":
            assert request.method == "GET"
            return httpx.Response(200, json={"models": [{"name": "small"}, {"name": "strong"}]})
        assert request.url.path == "/api/generate"
        assert request.method == "POST"
        body = json.loads(request.content)
        assert body["stream"] is False
        assert body["keep_alive"] == 0
        assert body["options"] == {"num_gpu": 0, "num_ctx": 2048, "num_predict": 256, "temperature": 0}
        prompts.append(body["prompt"])
        data = {"model": body["model"], "response": "fixture", "done": True}
        if body["model"] == "small":
            data.update(prompt_eval_count=12, eval_count=4, load_duration=1_500_000, eval_duration=3_000_000)
        return httpx.Response(200, json=data)

    with client_for(handle) as client:
        report = probe_models(client, ["small", "strong"], smoke_settings)
    assert prompts == [SMOKE_PROMPT, SMOKE_PROMPT]
    first, second = report["results"]
    assert first["status"] == second["status"] == "success"
    assert first["result"]["input_tokens"] == 12
    assert first["result"]["output_tokens"] == 4
    assert first["result"]["latency_ms"] >= 0
    assert first["ollama_timings_ms"]["load_duration"] == 1.5
    assert first["ollama_timings_ms"]["eval_duration"] == 3
    assert second["ollama_timings_ms"]["load_duration"] is None
    assert report["settings"]["max_concurrent_requests"] == 1
    assert second["result"]["input_tokens"] is None
    assert second["result"]["output_tokens"] is None


def test_missing_model_is_reported_without_generation(smoke_settings):
    def handle(request):
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": []})

    with client_for(handle) as client:
        report = probe_models(client, ["missing"], smoke_settings)
    assert report["results"][0]["status"] == "failure"
    assert "ollama pull missing" in report["results"][0]["error"]


def test_probe_resolves_untagged_model_to_installed_latest(smoke_settings):
    def handle(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "small:latest"}]})
        assert json.loads(request.content)["model"] == "small:latest"
        return httpx.Response(200, json={"done": True, "model": "small:latest", "response": "fixture"})

    with client_for(handle) as client:
        report = probe_models(client, ["small"], smoke_settings)
    entry = report["results"][0]
    assert entry["requested_model"] == "small"
    assert entry["result"]["model"] == "small:latest"


def test_probe_skips_remaining_models_after_generation_timeout(smoke_settings):
    def handle(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "small"}, {"name": "strong"}]})
        assert json.loads(request.content)["model"] == "small"
        raise httpx.ReadTimeout("fixture")

    with client_for(handle) as client:
        report = probe_models(client, ["small", "strong"], smoke_settings)
    first, second = report["results"]
    assert first["status"] == second["status"] == "failure"
    assert "timed out" in first["error"]
    assert "Skipped" in second["error"]


@pytest.mark.parametrize(
    ("outcome", "error"),
    [
        (httpx.ReadTimeout, InferenceTimeout),
        (httpx.ConnectError, InferenceError),
        (404, ModelUnavailable),
        (500, InferenceError),
        (200, MalformedResponse),
    ],
)
def test_generation_errors(outcome, error):
    def handle(_request):
        if isinstance(outcome, int):
            return httpx.Response(outcome, content=b"invalid json")
        raise outcome("fixture")

    with client_for(handle) as client, pytest.raises(error):
        generate(client, SMOKE_PROMPT, "small", {})


def test_insufficient_memory_is_reported(smoke_settings):
    def handle(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "small"}, {"name": "strong"}]})
        if json.loads(request.content)["model"] == "small":
            return httpx.Response(500, json={"error": "model requires more system memory"})
        return httpx.Response(200, json={"done": True, "model": "strong", "response": "fixture"})

    with client_for(handle) as client:
        report = probe_models(client, ["small", "strong"], smoke_settings)
        with pytest.raises(InsufficientMemory, match="Free RAM"):
            generate(client, SMOKE_PROMPT, "small", {})
    first, second = report["results"]
    assert first["status"] == "failure" and "insufficient memory" in first["error"]
    assert second["status"] == "success"


@pytest.mark.parametrize(
    "data",
    [
        {"done": False},
        {"done": True, "model": "small", "response": " "},
        {"done": True, "model": "small", "response": "fixture", "eval_duration": -1},
    ],
)
def test_invalid_generation_shape(data):
    with client_for(lambda _: httpx.Response(200, json=data)) as client:
        with pytest.raises(MalformedResponse):
            generate(client, SMOKE_PROMPT, "small", {})


def test_invalid_model_list():
    with client_for(lambda _: httpx.Response(200, json={"models": [{}]})) as client:
        with pytest.raises(MalformedResponse):
            list_models(client)


def test_probe_refuses_simulated_result(monkeypatch, mock_llm_client, smoke_settings):
    mock_result = asyncio.run(mock_llm_client.generate(SMOKE_PROMPT, "small"))
    monkeypatch.setattr(smoke_ollama, "generate", lambda *_: (mock_result, {}))

    with client_for(lambda _: httpx.Response(200, json={"models": [{"name": "small"}]})) as client:
        report = probe_models(client, ["small"], smoke_settings)

    entry = report["results"][0]
    assert entry["status"] == "failure"
    assert entry["error"] == "Simulated output cannot enter a real Ollama report"
    assert "result" not in entry
