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
from app.main import create_app
from app.schemas import PromptRequest, RoutingDecision


def post(app, payload):
    async def send():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await client.post("/gateway", json=payload)
    return asyncio.run(send())


@pytest.mark.parametrize("payload", [{}, {"prompt": ""}, {"prompt": "  "}, {"prompt": 7}, {"prompt": "x"*8001}])
def test_invalid_gateway_input(payload):
    assert post(create_app(), payload).status_code == 422


@pytest.mark.parametrize("tier,medium,expected", [
    ("simple", "strong", SMALL), ("complex", "small", STRONG),
    ("medium", "strong", STRONG), ("medium", "small", SMALL),
])
def test_classifier_to_mock(monkeypatch, tier, medium, expected):
    app = create_app()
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


def test_missing_classifier(tmp_path):
    app = create_app()
    app.dependency_overrides[get_policy] = lambda: ExperimentalComplexityPolicy(tmp_path, "strong")
    result = post(app, {"prompt": "hello"})
    assert result.status_code == 503 and str(tmp_path) not in result.text


class ReplacementPolicy:
    def route(self, request: PromptRequest) -> Route:
        return Route(RoutingDecision(tier="simple", selected_model=STRONG, reason="Fixture decision"), 0.4, "test-v2")


def test_replace_policy():
    app = create_app()
    app.dependency_overrides[get_policy] = ReplacementPolicy
    result = GatewayResponse.model_validate(post(app, {"prompt":"hello"}).json())
    assert result.selected_model == STRONG and result.routing_policy_version == "test-v2"


@pytest.mark.parametrize("scenario,code", [(MockScenario.TIMEOUT,504),(MockScenario.MISSING_MODEL,503),
                                          (MockScenario.MALFORMED_RESPONSE,502)])
def test_mock_failure(scenario, code):
    app = create_app()
    app.dependency_overrides[get_policy] = ReplacementPolicy
    app.dependency_overrides[get_mock_client] = lambda: MockLLMClient(scenario)
    assert post(app, {"prompt":"hello"}).status_code == code
