import asyncio
from pathlib import Path

import httpx
import pytest

from app.classifier.predict import ClassifierPrediction
from app.gateway import (
    SMALL, STRONG, ExperimentalComplexityPolicy, GatewayResponse, Route,
    get_mock_client, get_policy,
)
from app.llm.mock_client import MockLLMClient, MockScenario
from app.config import Settings
from app.main import create_app
from app.schemas import PromptRequest, RoutingDecision


@pytest.fixture
def gateway_app(tmp_path):
    return create_app(Settings(_env_file=None, gateway_database_path=tmp_path / "gateway.sqlite3"))


def post(app, payload):
    async def send():
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await client.post("/gateway", json=payload)
    return asyncio.run(send())


@pytest.mark.parametrize("payload", [{}, {"prompt": ""}, {"prompt": "  "}, {"prompt": 7}, {"prompt": "x"*8001}])
def test_invalid_gateway_input(payload, gateway_app):
    assert post(gateway_app, payload).status_code == 422
    with gateway_app.state.gateway_repository.database.connection() as db:
        assert db.execute("SELECT count(*) FROM gateway_requests").fetchone()[0] == 0


@pytest.mark.parametrize("tier,medium,expected", [
    ("simple", "strong", SMALL), ("complex", "small", STRONG),
    ("medium", "strong", STRONG), ("medium", "small", SMALL),
])
def test_classifier_to_mock(monkeypatch, tier, medium, expected, gateway_app):
    app = gateway_app
    prompt = "Write one sentence about a lighthouse."

    class Classifier:
        def predict_complexity(self, text):
            assert text == prompt
            return ClassifierPrediction(tier=tier, confidence=0.7, classifier_version="fixture")

    monkeypatch.setattr("app.gateway.load_classifier", lambda path: Classifier())
    app.dependency_overrides[get_policy] = lambda: ExperimentalComplexityPolicy(Path("."), medium)
    result = GatewayResponse.model_validate(post(app, {"prompt": prompt}).json())
    assert result.predicted_complexity == tier and result.classifier_confidence == 0.7
    assert result.selected_model == expected and result.simulated
    assert result.generated_response == f"[SIMULATED] Sample response for: {prompt}"
    assert "unvalidated" in result.routing_reason and result.processing_latency_ms > 0
    repository = app.state.gateway_repository
    persisted = repository.get_request(str(result.request_id))
    assert persisted["predicted_complexity"] == tier and persisted["selected_model"] == expected
    assert persisted["classifier_version"] == "fixture"
    assert persisted["status"] == "succeeded" and persisted["simulated"] == 1
    assert persisted["total_latency_ms"] == result.processing_latency_ms
    assert persisted["prompt"] is persisted["final_response"] is None
    attempt, = repository.get_attempts(str(result.request_id))
    assert attempt["status"] == "succeeded" and attempt["model_name"] == expected
    assert attempt["simulated"] == 1 and attempt["latency_ms"] >= 0
    assert attempt["prompt_tokens"] is attempt["completion_tokens"] is attempt["load_duration_ms"] is None


def test_missing_classifier(tmp_path, gateway_app):
    app = gateway_app
    app.dependency_overrides[get_policy] = lambda: ExperimentalComplexityPolicy(tmp_path, "strong")
    result = post(app, {"prompt": "hello"})
    assert result.status_code == 503 and str(tmp_path) not in result.text
    key = result.headers["X-Request-ID"]
    repository = app.state.gateway_repository
    assert repository.get_request(key)["error_type"] == "ClassifierError"
    assert repository.get_attempts(key) == []


class ReplacementPolicy:
    def route(self, request: PromptRequest) -> Route:
        return Route(RoutingDecision(tier="simple", selected_model=STRONG, reason="Fixture decision"), 0.4, "test-v2")


def test_replace_policy(gateway_app):
    app = gateway_app
    app.dependency_overrides[get_policy] = ReplacementPolicy
    result = GatewayResponse.model_validate(post(app, {"prompt":"hello"}).json())
    assert result.selected_model == STRONG and result.routing_policy_version == "test-v2"


@pytest.mark.parametrize("scenario,code", [(MockScenario.TIMEOUT,504),(MockScenario.MISSING_MODEL,503),
                                          (MockScenario.MALFORMED_RESPONSE,502)])
def test_mock_failure(scenario, code, gateway_app):
    app = gateway_app
    app.dependency_overrides[get_policy] = ReplacementPolicy
    app.dependency_overrides[get_mock_client] = lambda: MockLLMClient(scenario)
    response = post(app, {"prompt":"hello"})
    assert response.status_code == code
    key = response.headers["X-Request-ID"]
    repository = app.state.gateway_repository
    assert repository.get_request(key)["status"] == "failed"
    attempt, = repository.get_attempts(key)
    assert attempt["status"] == "failed" and attempt["error_type"]

def test_finalization_failure_does_not_repeat_generation(gateway_app, monkeypatch):
    from app.database import PersistenceError
    from app.request_repository import GatewayRepository
    calls = []

    class CountingMock(MockLLMClient):
        async def generate(self, prompt, model):
            calls.append(model)
            return await super().generate(prompt, model)

    def fail(*args, **kwargs):
        raise PersistenceError("private database detail")

    gateway_app.dependency_overrides[get_policy] = ReplacementPolicy
    gateway_app.dependency_overrides[get_mock_client] = CountingMock
    monkeypatch.setattr(GatewayRepository, "finish", fail)
    response = post(gateway_app, {"prompt":"hello"})
    assert response.status_code == 503 and "private" not in response.text
    assert calls == [STRONG]
    repository = gateway_app.state.gateway_repository
    key = response.headers["X-Request-ID"]
    assert repository.get_request(key)["status"] == "pending"
    assert repository.get_attempts(key)[0]["status"] == "pending"
