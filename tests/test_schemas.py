import pytest
from pydantic import ValidationError

from app.schemas import (
    ComplexityTier,
    ModelResponse,
    Prediction,
    PromptRequest,
    RoutingDecision,
    ValidationResult,
)
from app.schemas.request import MAX_PROMPT_LENGTH


@pytest.mark.parametrize("prompt", ["", "  \n\t", "a" * (MAX_PROMPT_LENGTH + 1), 123])
def test_invalid_prompt(prompt):
    with pytest.raises(ValidationError):
        PromptRequest(prompt=prompt)


def test_valid_prompt_preserves_formatting():
    prompt = " " + "a" * (MAX_PROMPT_LENGTH - 1)
    assert PromptRequest(prompt=prompt).prompt == prompt


def test_shared_contracts():
    model = ModelResponse(model="local", response="answer", latency_ms=2.0)
    assert model.model_dump(mode="json")["input_tokens"] is None
    assert model.output_tokens is None
    assert model.simulated is False
    prediction = Prediction(tier="simple", confidence=0.8)
    decision = RoutingDecision(selected_model="local", tier=prediction.tier, reason="example")
    assert decision.tier is ComplexityTier.SIMPLE
    assert ValidationResult(passed=True, reason="example").passed is True


@pytest.mark.parametrize("confidence", [-0.1, 1.1])
def test_invalid_confidence(confidence):
    with pytest.raises(ValidationError):
        Prediction(tier="medium", confidence=confidence)
