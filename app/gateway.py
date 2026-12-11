"""Mock-only gateway and replaceable prompt-to-route policy."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from time import perf_counter
from typing import Annotated, Literal, Protocol
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.answer_validation import AnswerContract, AnswerValidation, validate_answer
from app.classifier.predict import ClassifierError, ComplexityClassifier
from app.classifier.train import MODEL_DIR
from app.database import PersistenceError
from app.request_repository import GatewayRepository
from app.llm import InferenceError, InferenceTimeout, ModelUnavailable
from app.llm.mock_client import MockLLMClient
from app.schemas import ComplexityTier, PromptRequest, RoutingDecision

SMALL = "qwen2.5:1.5b-instruct"
STRONG = "qwen2.5:3b-instruct"


class GatewayRequest(PromptRequest):
    answer_contract: AnswerContract | None = None


class GatewayResponse(BaseModel):
    request_id: UUID
    predicted_complexity: ComplexityTier
    classifier_confidence: float = Field(ge=0, le=1)
    selected_model: str
    routing_reason: str
    routing_policy_version: str
    generated_response: str
    processing_latency_ms: float = Field(ge=0, allow_inf_nan=False)
    simulated: Literal[True]
    answer_validation: AnswerValidation


@dataclass(frozen=True)
class Route:
    decision: RoutingDecision
    confidence: float
    policy_version: str
    classifier_version: str | None = None


class RoutingPolicy(Protocol):
    def route(self, request: PromptRequest) -> Route: ...


@lru_cache(maxsize=1)
def load_classifier(directory: Path) -> ComplexityClassifier:
    return ComplexityClassifier.load(directory)


@dataclass(frozen=True)
class ExperimentalComplexityPolicy:
    model_dir: Path
    medium_candidate: Literal["small", "strong"]

    def route(self, request: PromptRequest) -> Route:
        prediction = load_classifier(self.model_dir).predict_complexity(request.prompt)
        tier = prediction.tier
        if tier == ComplexityTier.MEDIUM:
            model = SMALL if self.medium_candidate == "small" else STRONG
            reason = f"Medium complexity uses the configured {self.medium_candidate} candidate."
        elif tier == ComplexityTier.SIMPLE:
            model, reason = SMALL, "Simple complexity selects the smaller candidate."
        else:
            model, reason = STRONG, "Complex complexity selects the stronger candidate."
        decision = RoutingDecision(tier=tier, selected_model=model,
                                   reason=f"Experimental, unvalidated policy. {reason}")
        return Route(decision, prediction.confidence, "experimental-complexity-v1", prediction.classifier_version)


def get_policy(request: Request) -> RoutingPolicy:
    settings = request.app.state.settings
    return ExperimentalComplexityPolicy(settings.gateway_classifier_dir or MODEL_DIR,
                                        settings.gateway_medium_candidate)


def get_mock_client() -> MockLLMClient:
    return MockLLMClient()


def get_repository(request: Request) -> GatewayRepository:
    return request.app.state.gateway_repository


def inference_failure(error: InferenceError) -> tuple[int, str]:
    if isinstance(error, ModelUnavailable):
        return 503, "Mock candidate unavailable"
    if isinstance(error, InferenceTimeout):
        return 504, "Mock inference timed out"
    return 502, "Mock inference failed"


router = APIRouter()


@router.post("/gateway", response_model=GatewayResponse, tags=["Gateway"],
             summary="Route a prompt and generate a simulated response",
             description="Experimental complexity routing with offline mock inference. "
                         "Model suitability and routing quality are unvalidated.",
             responses={502: {"description": "Mock inference failed"},
                        503: {"description": "Classifier, candidate or persistence unavailable"},
                        504: {"description": "Mock inference timeout"}})
async def gateway(request: GatewayRequest, policy: Annotated[RoutingPolicy, Depends(get_policy)],
                  client: Annotated[MockLLMClient, Depends(get_mock_client)],
                  repository: Annotated[GatewayRepository, Depends(get_repository)]) -> GatewayResponse:
    started = perf_counter()
    request_id = uuid4()
    key = str(request_id)

    def elapsed_ms() -> float:
        return (perf_counter() - started) * 1000

    try:
        await run_in_threadpool(repository.create, key, request.prompt, simulated=True)
        try:
            route = await run_in_threadpool(policy.route, PromptRequest(prompt=request.prompt))
        except ClassifierError as exc:
            message = "Complexity classifier unavailable"
            await run_in_threadpool(repository.finish, key, elapsed_ms(),
                                    error=("ClassifierError", message))
            raise HTTPException(503, message, headers={"X-Request-ID": key}) from exc

        await run_in_threadpool(repository.start_attempt, key, route.decision, route.confidence,
                                route.classifier_version, route.policy_version)
        inference_started = perf_counter()
        try:
            result = await client.generate(request.prompt, route.decision.selected_model)
        except InferenceError as exc:
            attempt_latency = (perf_counter() - inference_started) * 1000
            status, message = inference_failure(exc)
            await run_in_threadpool(repository.finish, key, elapsed_ms(), attempt_number=1,
                                    attempt_latency_ms=attempt_latency, error=(type(exc).__name__, message))
            raise HTTPException(status, message, headers={"X-Request-ID": key}) from exc

        attempt_latency = (perf_counter() - inference_started) * 1000
        validation = validate_answer(result.response, request.answer_contract)
        response = GatewayResponse(
            request_id=request_id, predicted_complexity=route.decision.tier,
            classifier_confidence=route.confidence, selected_model=result.model,
            routing_reason=route.decision.reason, routing_policy_version=route.policy_version,
            generated_response=result.response, simulated=result.simulated, processing_latency_ms=elapsed_ms(), answer_validation=validation,
        )
        await run_in_threadpool(repository.finish, key, response.processing_latency_ms,
                                attempt_number=1, attempt_latency_ms=attempt_latency, response=result,
                                validation=validation)
    except PersistenceError as exc:
        raise HTTPException(503, "Gateway persistence unavailable", headers={"X-Request-ID": key}) from exc
    return response
