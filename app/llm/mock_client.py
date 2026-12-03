"""Deterministic, offline implementation of the planned async client contract."""

from enum import StrEnum

from app.llm import InferenceTimeout, MalformedResponse, ModelUnavailable
from app.schemas import ModelResponse, PromptRequest


class MockScenario(StrEnum):
    SUCCESS = "success"
    TIMEOUT = "timeout"
    MISSING_MODEL = "missing_model"
    MALFORMED_RESPONSE = "malformed_response"


class MockLLMClient:
    def __init__(self, scenario: MockScenario | str = MockScenario.SUCCESS) -> None:
        self.set_scenario(scenario)

    def set_scenario(self, scenario: MockScenario | str) -> None:
        self._scenario = MockScenario(scenario)

    async def generate(self, prompt: str, model: str) -> ModelResponse:
        validated = PromptRequest(prompt=prompt)
        match self._scenario:
            case MockScenario.TIMEOUT:
                raise InferenceTimeout("Simulated inference timeout")
            case MockScenario.MISSING_MODEL:
                raise ModelUnavailable(f"Simulated missing model: {model}")
            case MockScenario.MALFORMED_RESPONSE:
                raise MalformedResponse("Simulated invalid upstream response")

        return ModelResponse(
            model=model,
            response=f"[SIMULATED] Sample response for: {validated.prompt}",
            latency_ms=0.0,
            simulated=True,
        )
