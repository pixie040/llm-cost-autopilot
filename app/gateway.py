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

from app.answer_validation import AnswerContract, AnswerValidation, ValidationStatus, validate_answer
from app.classifier.predict import ClassifierError, ComplexityClassifier
from app.classifier.train import MODEL_DIR
from app.database import PersistenceError
from app.escalation import (
    ELIGIBLE_FAILURES, MAX_ATTEMPTS, SMALL, STRONG, EscalationPolicy,
    EscalationReason, ExperimentalEscalationPolicy,
)
from app.request_repository import GatewayRepository
from app.llm import InferenceError, InferenceTimeout, MalformedResponse, ModelUnavailable
from app.llm.mock_client import MockLLMClient
from app.schemas import ComplexityTier, ModelResponse, PromptRequest, RoutingDecision

class GatewayRequest(PromptRequest):
    answer_contract: AnswerContract | None = None


class EscalationDetails(BaseModel):
    enabled: bool
    performed: bool
    reason: EscalationReason
    policy_version: str
    initial_model: str
    final_model: str
    attempt_count: int
    max_attempts: int
    initial_validation_status: ValidationStatus
    final_validation_status: ValidationStatus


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
    escalation: EscalationDetails | None = None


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


def get_escalation_policy(request: Request) -> EscalationPolicy:
    return ExperimentalEscalationPolicy(request.app.state.settings.gateway_escalation_enabled)


router = APIRouter()


@router.post("/gateway", response_model=GatewayResponse, tags=["Gateway"],
             summary="Route a prompt and generate a simulated response",
             description="Experimental complexity routing with offline mock inference. "
                         "Model suitability and routing quality are unvalidated.",
             responses={500: {"description": "Answer validator failed"},
                        502: {"description": "Mock inference failed"},
                        503: {"description": "Classifier, candidate or persistence unavailable"},
                        504: {"description": "Mock inference timeout"}})
async def gateway(request: GatewayRequest, policy: Annotated[RoutingPolicy, Depends(get_policy)],
                  client: Annotated[MockLLMClient, Depends(get_mock_client)],
                  repository: Annotated[GatewayRepository, Depends(get_repository)],
                  escalation_policy: Annotated[EscalationPolicy, Depends(get_escalation_policy)],
                  http_request: Request) -> GatewayResponse:
    started = perf_counter()
    request_id = uuid4()
    key = str(request_id)

    def elapsed_ms() -> float:
        return (perf_counter() - started) * 1000

    async def execute(model: str, number: int) -> tuple[ModelResponse, AnswerValidation, float]:
        inference_started = perf_counter()
        try:
            result = await client.generate(request.prompt, model)
            if result.model != model or not result.simulated:
                raise MalformedResponse("Mock result does not match the requested simulated attempt")
        except InferenceError as exc:
            attempt_latency = (perf_counter() - inference_started) * 1000
            status, message = inference_failure(exc)
            await run_in_threadpool(repository.finish, key, elapsed_ms(), attempt_number=number,
                                    attempt_latency_ms=attempt_latency, error=(type(exc).__name__, message))
            raise HTTPException(status, message, headers={"X-Request-ID": key}) from exc

        attempt_latency = (perf_counter() - inference_started) * 1000
        try:
            validation = validate_answer(result.response, request.answer_contract)
        except Exception as exc:
            message = "Answer validator unavailable"
            await run_in_threadpool(repository.finish, key, elapsed_ms(), attempt_number=number,
                                    attempt_latency_ms=attempt_latency, response=result,
                                    error=("ValidatorError", message))
            raise HTTPException(500, message, headers={"X-Request-ID": key}) from exc
        return result, validation, attempt_latency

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
        initial_model = route.decision.selected_model
        first, initial_validation, attempt_latency = await execute(initial_model, 1)
        reason = escalation_policy.decide(initial_model, initial_validation)
        number = 1
        latest = selected = first
        latest_validation = final_validation = initial_validation
        if reason == "deterministic_validation_failed":
            eligible = (
                escalation_policy.enabled and initial_model == SMALL
                and request.answer_contract is not None and initial_validation.status == "FAIL"
                and initial_validation.rule == request.answer_contract.kind
                and (initial_validation.rule, initial_validation.reason) in ELIGIBLE_FAILURES
            )
            if not eligible:
                reason = "ineligible_failure"
            else:
                if await http_request.is_disconnected():
                    raise HTTPException(499, "Client disconnected", headers={"X-Request-ID": key})
                await run_in_threadpool(repository.reserve_escalation, key, first, initial_validation,
                                        attempt_latency, STRONG, reason, escalation_policy.version)
                if await http_request.is_disconnected():
                    raise HTTPException(499, "Client disconnected", headers={"X-Request-ID": key})
                number = MAX_ATTEMPTS
                latest, latest_validation, attempt_latency = await execute(STRONG, number)
                if latest_validation.status == "PASS":
                    selected, final_validation = latest, latest_validation

        response = GatewayResponse(
            request_id=request_id, predicted_complexity=route.decision.tier,
            classifier_confidence=route.confidence, selected_model=selected.model,
            routing_reason=route.decision.reason, routing_policy_version=route.policy_version,
            generated_response=selected.response, simulated=selected.simulated,
            processing_latency_ms=elapsed_ms(), answer_validation=final_validation,
            escalation=EscalationDetails(
                enabled=escalation_policy.enabled, performed=number == MAX_ATTEMPTS, reason=reason,
                policy_version=escalation_policy.version, initial_model=initial_model, final_model=selected.model,
                attempt_count=number, max_attempts=MAX_ATTEMPTS if escalation_policy.enabled else 1,
                initial_validation_status=initial_validation.status, final_validation_status=final_validation.status,
            ),
        )
        await run_in_threadpool(repository.finish, key, response.processing_latency_ms,
                                attempt_number=number, attempt_latency_ms=attempt_latency, response=latest,
                                validation=latest_validation, final_response=selected, escalation_reason=reason,
                                escalation_policy_version=escalation_policy.version)
    except PersistenceError as exc:
        raise HTTPException(503, "Gateway persistence unavailable", headers={"X-Request-ID": key}) from exc
    return response
