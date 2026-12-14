import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.gateway import Route, get_policy
from app.llm import InferenceTimeout, MalformedResponse, ModelUnavailable
from app.llm.ollama_gateway import OllamaGateway
from app.llm.registry import ModelRegistry
from app.main import create_app
from app.request_repository import GatewayRepository
from app.schemas import RoutingDecision

SMALL = "fixture:small"
FALLBACK = "other:versioned"
DIGEST = "a" * 64


def config():
    return dict(small_id="small", strong_id="strong", fallback_id="fallback", models=[
        dict(id="small", tag=SMALL, resource_rank=1, expected_digest=DIGEST),
        dict(id="strong", tag="fixture:strong", resource_rank=2),
        dict(id="fallback", tag=FALLBACK, resource_rank=3, context_tokens=1024, output_tokens=64),
        dict(id="disabled", tag="extra:v1", enabled=False, resource_rank=4),
    ])


def inventory(digest=DIGEST):
    return httpx.Response(200, json={"models": [{"name": SMALL, "digest": digest}, {"name": FALLBACK}]})


def generation(**overrides):
    fields = dict(model=SMALL, response="answer", done=True)
    return httpx.Response(200, json={**fields, **overrides})


def adapter(handler, registry=None):
    return OllamaGateway("http://localhost", ModelRegistry.model_validate(registry or config()),
                         transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("update", [
    {"id": "small"}, {"tag": SMALL}, {"enabled": False}, {"resource_rank": -1},
    {"context_tokens": 3}, {"output_tokens": 0}, {"timeout_seconds": 0}, {"tag": "x:latest"},
])
def test_invalid_registry(update):
    settings = config()
    settings["models"][2].update(update)
    with pytest.raises(ValidationError):
        ModelRegistry.model_validate(settings)


@pytest.mark.parametrize("payload", [
    {"model": FALLBACK}, {"done": False}, {"eval_count": True}, {"prompt_eval_count": -1},
    {"eval_count": 2**63}, {"load_duration": 2.5}, {"total_duration": -1}, {"done_reason": []},
])
def test_malformed_generation(payload):
    def handler(request):
        return inventory() if request.method == "GET" else generation(**payload)

    with pytest.raises(MalformedResponse):
        asyncio.run(adapter(handler).generate("Fixture only", SMALL))


@pytest.mark.parametrize("failure", ["missing", "disabled", "wrong_digest", "changed_digest", "connection", "timeout"])
def test_failed_operation_never_repeats_generation(failure):
    calls = []

    async def handler(request):
        calls.append(request.method)
        if request.method == "POST":
            if failure == "timeout":
                await asyncio.sleep(5)
            return generation()
        if failure == "connection":
            raise httpx.ConnectError("local endpoint offline")
        if failure == "missing":
            return httpx.Response(200, json={"models": []})
        if failure == "wrong_digest" or (failure == "changed_digest" and len(calls) == 3):
            return inventory("b" * 64)
        return inventory()

    registry = config()
    registry["models"][0]["timeout_seconds"] = 0.1 if failure == "timeout" else 10
    error = InferenceTimeout if failure == "timeout" else ModelUnavailable
    with pytest.raises(error):
        asyncio.run(adapter(handler, registry).generate("Fixture", "extra:v1" if failure == "disabled" else SMALL))
    assert calls.count("POST") == int(failure in {"changed_digest", "timeout"})


def test_concurrency_and_cancellation():
    async def exercise():
        started = asyncio.Event()
        posts = []

        async def handler(request):
            if request.method == "GET":
                return inventory()
            prompt = json.loads(request.content)["prompt"]
            posts.append(prompt)
            if prompt == "First":
                started.set()
                await asyncio.Event().wait()
            return generation()

        client = adapter(handler)
        first = asyncio.create_task(client.generate("First", SMALL))
        await asyncio.wait_for(started.wait(), 3)
        second = asyncio.create_task(client.generate("Second", SMALL))
        await asyncio.sleep(0)
        assert posts == ["First"]
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        result = await asyncio.wait_for(second, 3)
        assert result.input_tokens is result.total_duration_ms is result.truncated is None
        assert posts == ["First", "Second"]

    asyncio.run(exercise())


class FixturePolicy:
    def route(self, request):
        return Route(RoutingDecision(tier="simple", selected_model=SMALL, reason="Fixture"), 0.9, "fixture")


@pytest.mark.parametrize("scenario", ["escalate", "unverified", "failed", "persistence"])
def test_real_gateway_lifecycle(tmp_path, scenario, monkeypatch):
    from app.database import PersistenceError

    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps(config()), encoding="utf-8")
    app = create_app(Settings(gateway_database_path=tmp_path / "gateway.db",
                              gateway_inference_mode="real", gateway_model_registry=registry,
                              gateway_escalation_enabled=True))
    models = []

    def handler(request):
        if request.method == "GET":
            return inventory()
        data = json.loads(request.content)
        assert data["prompt"] == "Private fixture prompt"
        assert data["stream"] is False
        assert data["options"]["num_gpu"] == 0
        assert set(data) == {"model", "prompt", "stream", "keep_alive", "options"}
        tag = data["model"]
        models.append(tag)
        if scenario == "failed":
            return httpx.Response(507, text="private upstream text")
        return generation(model=tag, response="correct" if tag == FALLBACK else "wrong",
                          done_reason="length" if tag == SMALL else "stop", eval_count=4,
                          prompt_eval_count=7, total_duration=5_500_000, load_duration=1_000_000,
                          prompt_eval_duration=2_000_000, eval_duration=2_500_000)

    app.state.ollama_gateway.transport = httpx.MockTransport(handler)
    app.dependency_overrides[get_policy] = FixturePolicy
    if scenario == "persistence":
        def fail(*args, **kwargs):
            raise PersistenceError("fixture failure")

        monkeypatch.setattr(GatewayRepository, "finish", fail)

    with TestClient(app) as client:
        assert client.get("/gateway/status").json()["inference_mode"] == "real"
        data = {"prompt": "Private fixture prompt"}
        if scenario == "escalate":
            data["answer_contract"] = {"kind": "exact_text", "expected": "correct"}
        result = client.post("/gateway", json=data)
        if scenario in {"failed", "persistence"}:
            assert result.status_code == (502 if scenario == "failed" else 503)
            key = result.headers["x-request-id"]
        else:
            assert result.status_code == 200, result.text
            body = result.json()
            key = body["request_id"]
            assert body["simulated"] is False
            assert body["selected_model"] == (FALLBACK if scenario == "escalate" else SMALL)
            assert body["total_duration_ms"] == 5.5
            assert body["inference_wall_ms"] >= 0
            assert body["input_tokens"] == 7
            assert body["answer_validation"]["status"] == ("PASS" if scenario == "escalate" else "UNVERIFIED")
        if scenario in {"escalate", "unverified"}:
            feedback = client.put(f"/requests/{key}/feedback", json={"rating": "helpful"})
            assert feedback.status_code == 201, feedback.text
            assert feedback.json()["simulated"] is False
            assert feedback.json()["model"] == body["selected_model"]
        history = client.get(f"/requests/{key}/attempts")
        assert history.status_code == 200
        assert "private" not in history.text
        assert client.get("/analytics/summary", params={"simulated": "false"}).status_code == 200
    assert models == ([SMALL, FALLBACK] if scenario == "escalate" else [SMALL])
    rows = app.state.gateway_repository.get_attempts(key)
    assert rows[0]["status"] == {"failed": "failed", "persistence": "pending"}.get(scenario, "succeeded")
    if scenario in {"escalate", "unverified"}:
        assert rows[0]["model_digest"] == DIGEST
        assert rows[0]["truncated"] == 1
        assert rows[0]["generation_duration_ms"] == 2.5


@pytest.mark.parametrize("collision", [False, True])
def test_schema_four_upgrade_preserves_rows_or_rolls_back(tmp_path, collision):
    from app.database import Database, PersistenceError
    from app.request_repository import GatewayRepository

    database = Database(tmp_path / "history.db")
    database.initialize()
    repository = GatewayRepository(database)
    repository.create("historical", "Fixture", simulated=True)
    with database.transaction() as connection:
        for column in ("model_digest", "total_duration_ms", "prompt_eval_duration_ms", "generation_duration_ms"):
            connection.execute(f"ALTER TABLE inference_attempts DROP COLUMN {column}")
        if collision:
            connection.execute("ALTER TABLE inference_attempts ADD COLUMN generation_duration_ms REAL")
        connection.execute("PRAGMA user_version=4")
    if collision:
        with pytest.raises(PersistenceError):
            database.initialize()
    else:
        database.initialize()
    assert repository.get_request("historical")["simulated"] == 1
    with database.connection() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == (4 if collision else 5)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(inference_attempts)")}
        assert ("model_digest" in columns) is not collision


def test_dashboard_uses_status_timeout_and_does_not_resubmit():
    from dashboard.api_client import APIClient, APIError
    from app.schemas.gateway import GatewayRequest

    requests = []

    def handler(request):
        requests.append(request.method)
        if request.method == "GET":
            return httpx.Response(200, json={
                "inference_mode": "real", "escalation_enabled": True, "request_timeout_seconds": 630,
            })
        assert request.extensions["timeout"]["read"] == 630
        raise httpx.ReadTimeout("fixture")

    with APIClient("http://localhost", transport=httpx.MockTransport(handler)) as client:
        assert client.status().inference_mode == "real"
        with pytest.raises(APIError, match="Check history"):
            client.gateway(GatewayRequest(prompt="A standalone fixture"))
    assert requests == ["GET", "POST"]
