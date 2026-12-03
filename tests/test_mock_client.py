import asyncio

import pytest
from pydantic import ValidationError

from app.llm import InferenceTimeout, MalformedResponse, ModelUnavailable
from app.llm.mock_client import MockScenario
from app.schemas import ModelResponse


def test_mock_success_is_deterministic_and_marked(mock_llm_client):
    first = asyncio.run(mock_llm_client.generate("Explain recursion.", "test:model"))
    second = asyncio.run(mock_llm_client.generate("Explain recursion.", "test:model"))
    assert isinstance(first, ModelResponse)
    assert first == second
    assert first.model == "test:model"
    assert first.response == "[SIMULATED] Sample response for: Explain recursion."
    assert first.model_dump(mode="json")["simulated"] is True
    assert first.input_tokens is None and first.output_tokens is None
    assert first.latency_ms == 0.0
    with pytest.raises(ValidationError):
        first.simulated = False


@pytest.mark.parametrize(
    ("scenario", "expected_error"),
    [
        (MockScenario.TIMEOUT, InferenceTimeout),
        (MockScenario.MISSING_MODEL, ModelUnavailable),
        (MockScenario.MALFORMED_RESPONSE, MalformedResponse),
    ],
)
def test_mock_failure_and_reset(mock_llm_factory, scenario, expected_error):
    client = mock_llm_factory(scenario)
    for _ in range(2):
        with pytest.raises(expected_error, match="Simulated"):
            asyncio.run(client.generate("Explain recursion.", "test:model"))
    client.set_scenario(MockScenario.SUCCESS)
    assert asyncio.run(client.generate("Explain recursion.", "test:model")).simulated


def test_invalid_mock_scenario(mock_llm_client):
    with pytest.raises(ValueError):
        mock_llm_client.set_scenario("unknown")


def test_mock_rejects_blank_prompt(mock_llm_client):
    with pytest.raises(ValidationError):
        asyncio.run(mock_llm_client.generate("  ", "test:model"))
