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

from app.classifier.predict import ClassifierError, ComplexityClassifier
from app.classifier.train import MODEL_DIR
from app.llm import InferenceError, InferenceTimeout, ModelUnavailable
from app.llm.mock_client import MockLLMClient
from app.schemas import ComplexityTier, Prediction, PromptRequest, RoutingDecision

SMALL = "qwen2.5:1.5b-instruct"
STRONG = "qwen2.5:3b-instruct"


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


@dataclass(frozen=True)
class Route:
    decision: RoutingDecision
    confidence: float
    policy_version: str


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
        prediction: Prediction = load_classifier(self.model_dir).predict_complexity(request.prompt)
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
        return Route(decision, prediction.confidence, "experimental-complexity-v1")


def get_policy(request: Request) -> RoutingPolicy:
    settings = request.app.state.settings
    return ExperimentalComplexityPolicy(settings.gateway_classifier_dir or MODEL_DIR,
                                        settings.gateway_medium_candidate)


def get_mock_client() -> MockLLMClient:
    return MockLLMClient()


router = APIRouter()


@router.post("/gateway", response_model=GatewayResponse, tags=["Gateway"],
             summary="Route a prompt and generate a simulated response",
             description="Experimental complexity routing with offline mock inference. "
                         "Model suitability and routing quality are unvalidated.",
             responses={502: {"description": "Mock inference failed"},
                        503: {"description": "Classifier or candidate unavailable"},
                        504: {"description": "Mock inference timeout"}})
async def gateway(request: PromptRequest, policy: Annotated[RoutingPolicy, Depends(get_policy)],
                  client: Annotated[MockLLMClient, Depends(get_mock_client)]) -> GatewayResponse:
    started = perf_counter()
    try:
        route = await run_in_threadpool(policy.route, request)
        result = await client.generate(request.prompt, route.decision.selected_model)
    except ClassifierError as exc:
        raise HTTPException(503, "Complexity classifier unavailable") from exc
    except ModelUnavailable as exc:
        raise HTTPException(503, "Mock candidate unavailable") from exc
    except InferenceTimeout as exc:
        raise HTTPException(504, "Mock inference timed out") from exc
    except InferenceError as exc:
        raise HTTPException(502, "Mock inference failed") from exc
    return GatewayResponse(request_id=uuid4(), predicted_complexity=route.decision.tier,
                           classifier_confidence=route.confidence, selected_model=result.model,
                           routing_reason=route.decision.reason, routing_policy_version=route.policy_version,
                           generated_response=result.response, simulated=result.simulated,
                           processing_latency_ms=(perf_counter()-started)*1000)
