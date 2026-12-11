"""Read-only operational analytics for the local gateway."""
import json
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app import analytics_service
from app.answer_validation import reject_constant, unique_object
from app.analytics_repository import AnalyticsRepository
from app.database import PersistenceError
from app.schemas.analytics import (
    AnalyticsCosts, AnalyticsModels, AnalyticsQuery, AnalyticsSummary, AnalyticsTimeseries,
    ShadowPricing, TimeseriesQuery,
)

router = APIRouter(prefix="/analytics", tags=["Local analytics"],
                   responses={503: {"description": "Analytics storage or pricing configuration unavailable"}})


def get_repository(request: Request) -> Iterator[AnalyticsRepository]:
    try:
        yield AnalyticsRepository(request.app.state.gateway_repository.database)
    except PersistenceError as exc:
        raise HTTPException(503, "Analytics storage unavailable") from exc


def get_shadow_pricing(request: Request) -> ShadowPricing | None:
    path: Path | None = request.app.state.settings.gateway_shadow_pricing_path
    if path is None:
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal,
                         object_pairs_hook=unique_object, parse_constant=reject_constant)
        return ShadowPricing.model_validate(raw)
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "Shadow pricing configuration unavailable") from exc


Filters = Annotated[AnalyticsQuery, Query()]
Repository = Annotated[AnalyticsRepository, Depends(get_repository)]


@router.get("/summary", summary="Summarize request, latency, validation and feedback metrics")
def summary(query: Filters, repository: Repository) -> AnalyticsSummary:
    with repository.snapshot(query) as snapshot:
        return analytics_service.summary(snapshot, query)


@router.get("/models", summary="Attribute routing, inference, responses and feedback to models")
def models(query: Filters, repository: Repository) -> AnalyticsModels:
    with repository.snapshot(query) as snapshot:
        return analytics_service.models(snapshot, query)


@router.get("/timeseries", summary="Group the request cohort into observed UTC intervals")
def timeseries(query: Annotated[TimeseriesQuery, Query()], repository: Repository) -> AnalyticsTimeseries:
    with repository.snapshot(query) as snapshot:
        return analytics_service.timeseries(snapshot, query)


@router.get("/costs", summary="Estimate hypothetical token costs and report coverage")
def costs(query: Filters, repository: Repository,
          pricing: Annotated[ShadowPricing | None, Depends(get_shadow_pricing)]) -> AnalyticsCosts:
    with repository.snapshot(query) as snapshot:
        return analytics_service.costs(snapshot, query, pricing)
