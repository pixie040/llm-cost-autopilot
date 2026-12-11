"""Typed responses and shared filters for local operational analytics."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.schemas.history import ExecutionStatus
from app.schemas.prediction import ComplexityTier


class AnalyticsQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    simulated: bool | None = None
    initial_model: str | None = Field(default=None, min_length=1, max_length=256)
    final_model: str | None = Field(default=None, min_length=1, max_length=256)
    predicted_complexity: ComplexityTier | None = None
    status: ExecutionStatus | None = None

    @field_validator("start", "end", mode="before")
    @classmethod
    def require_iso_timestamp(cls, value):
        if isinstance(value, str) and "T" not in value:
            raise ValueError("Use an ISO 8601 timestamp with a timezone")
        return value

    @model_validator(mode="after")
    def validate_range(self):
        try:
            self.end = (self.end or datetime.now(UTC)).astimezone(UTC)
            self.start = (self.start.astimezone(UTC) if self.start else self.end - timedelta(days=7))
        except OverflowError as exc:
            raise ValueError("Time range is outside supported UTC dates") from exc
        if not timedelta(0) < self.end - self.start <= timedelta(days=31):
            raise ValueError("Time range must be positive and at most 31 days")
        return self


class TimeseriesQuery(AnalyticsQuery):
    interval: Literal["hour", "day"] = "day"


class ValidationCounts(BaseModel):
    passed: int = 0
    failed: int = 0
    unverified: int = 0
    missing: int = 0


class Latency(BaseModel):
    samples: int = 0
    mean_ms: float | None = None
    p50_ms: float | None = None
    p95_ms: float | None = None
    min_ms: float | None = None
    max_ms: float | None = None


class FeedbackCounts(BaseModel):
    helpful: int = 0
    unhelpful: int = 0
    count: int = 0


class FeedbackBreakdown(FeedbackCounts):
    value: str | None


class FeedbackAnalytics(FeedbackCounts):
    eligible_answers: int = 0
    coverage: float | None = None
    helpful_proportion: float | None = None
    by_final_model: list[FeedbackBreakdown] = Field(default_factory=list)
    by_complexity: list[FeedbackBreakdown] = Field(default_factory=list)
    by_final_validation: list[FeedbackBreakdown] = Field(default_factory=list)


class RequestMetrics(BaseModel):
    total: int = 0
    completed: int = 0
    succeeded: int = 0
    failed: int = 0
    pending: int = 0
    interrupted: int = 0
    attempts: int = 0
    requests_with_attempts: int = 0
    average_attempts: float | None = None
    single_attempt: int = 0
    two_attempts: int = 0
    requests_with_completed_attempts: int = 0
    escalations: int = 0
    escalation_rate: float | None = None


class SummaryGroup(BaseModel):
    simulated: bool
    requests: RequestMetrics
    initial_models: dict[str, int]
    final_models: dict[str, int]
    predicted_complexity: dict[str, int]
    request_latency: Latency
    attempt_latency: Latency
    attempt_validation: ValidationCounts
    final_validation: ValidationCounts
    returned_answers: int
    validation_coverage: float | None
    conclusive_pass_rate: float | None
    before_escalation: ValidationCounts
    after_escalation: ValidationCounts
    recovery_eligible: int
    contract_recoveries: int
    recovery_rate: float | None
    feedback: FeedbackAnalytics


class AnalyticsSummary(BaseModel):
    query: AnalyticsQuery
    groups: list[SummaryGroup]


class ModelMetrics(BaseModel):
    simulated: bool
    model: str
    initial_routes: int = 0
    final_responses: int = 0
    attempts: int = 0
    succeeded: int = 0
    failed: int = 0
    validation: ValidationCounts = Field(default_factory=ValidationCounts)
    latency: Latency = Field(default_factory=Latency)
    input_tokens: int | None = None
    output_tokens: int | None = None
    input_samples: int = 0
    output_samples: int = 0
    feedback: FeedbackCounts = Field(default_factory=FeedbackCounts)


class AnalyticsModels(BaseModel):
    query: AnalyticsQuery
    models: list[ModelMetrics]


class TimeBucket(BaseModel):
    bucket_start: AwareDatetime
    simulated: bool
    requests: int
    succeeded: int
    failed: int
    attempts: int
    escalations: int
    feedback: int
    initial_models: dict[str, int]


class AnalyticsTimeseries(BaseModel):
    query: TimeseriesQuery
    buckets: list[TimeBucket]


Rate = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=6, allow_inf_nan=False)]
ModelTag = Annotated[str, StringConstraints(min_length=1, max_length=256, strip_whitespace=True)]


class TokenRates(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_per_million: Rate
    output_per_million: Rate


class ShadowPricing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(min_length=1, max_length=100)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    rates: dict[ModelTag, TokenRates] = Field(min_length=1, max_length=100)


class CostGroup(BaseModel):
    simulated: bool
    status: Literal["unavailable", "partial", "complete"]
    attempts: int
    completed_attempts: int
    estimated_attempts: int
    excluded_attempts: int
    missing_usage_attempts: int
    missing_rate_attempts: int
    requests_with_attempts: int
    fully_estimated_requests: int
    attempt_coverage: float | None
    estimated_subtotal: Decimal | None
    complete_total: Decimal | None


class Counterfactual(BaseModel):
    baseline: Literal["always_stronger"] = "always_stronger"
    status: Literal["unavailable"] = "unavailable"
    reason: Literal["approved_paired_evidence_required"] = "approved_paired_evidence_required"
    savings_percentage: None = None


class AnalyticsCosts(BaseModel):
    query: AnalyticsQuery
    basis: Literal["hypothetical"] = "hypothetical"
    currency: str | None
    pricing_version: str | None
    groups: list[CostGroup]
    counterfactual: Counterfactual = Field(default_factory=Counterfactual)
