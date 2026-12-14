"""Typed HTTP boundary for the local Streamlit dashboard."""
from typing import Literal, TypeVar
from uuid import UUID

import httpx
from pydantic import BaseModel, ValidationError

from app.schemas.analytics import (
    AnalyticsCosts, AnalyticsModels, AnalyticsQuery, AnalyticsSummary, AnalyticsTimeseries, TimeseriesQuery,
)
from app.schemas.feedback import FeedbackInput, FeedbackRecord
from app.schemas.gateway import GatewayRequest, GatewayResponse, GatewayStatus
from app.schemas.history import AttemptPage, HistoryQuery, RequestDetail, RequestPage

T = TypeVar("T", bound=BaseModel)
HTTP_MESSAGES = {
    404: "The requested record was not found.",
    409: "This request does not have an eligible returned answer for feedback.",
    422: "The backend rejected the input. Check its format and constraints.",
    500: "The backend could not process the request.",
    502: "The backend could not complete inference.",
    503: "A required backend service is unavailable. Check the server setup.",
    504: "The gateway timed out. Check request history before submitting again.",
}


class APIError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class Health(BaseModel):
    status: Literal["ok"]


class APIClient:
    def __init__(self, base_url: str, *, transport: httpx.BaseTransport | None = None) -> None:
        self.inference_mode: Literal["mock", "real"] | None = None
        self.gateway_timeout = 200.0
        self.http = httpx.Client(base_url=base_url, timeout=httpx.Timeout(15, connect=2),
                                 trust_env=False, follow_redirects=False, transport=transport)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.http.close()

    def request(self, method: str, path: str, schema: type[T], *,
                query: BaseModel | None = None, body: BaseModel | None = None) -> T:
        try:
            response = self.http.request(
                method, path,
                params=query.model_dump(mode="json", exclude_none=True) if query else None,
                json=body.model_dump(mode="json", exclude_none=True) if body else None,
                timeout=httpx.Timeout(self.gateway_timeout, connect=2) if method == "POST" else httpx.USE_CLIENT_DEFAULT,
            )
        except httpx.TimeoutException as exc:
            text = "Request timed out. Check history before submitting again." if method == "POST" else "The backend did not respond in time."
            raise APIError(text) from exc
        except httpx.RequestError as exc:
            raise APIError("Could not connect to the backend. Verify that FastAPI is running.") from exc
        if not response.is_success:
            raise APIError(HTTP_MESSAGES.get(response.status_code,"The backend returned an unexpected error."),
                           response.status_code)
        try:
            return schema.model_validate_json(response.content)
        except ValidationError as exc:
            text = "The backend returned an unexpected response."
            if method == "POST":
                text += " Check history before submitting again."
            raise APIError(text) from exc

    def health(self) -> Health:
        return self.request("GET","/health",Health)

    def status(self) -> GatewayStatus:
        status = self.request("GET", "/gateway/status", GatewayStatus)
        self.inference_mode = status.inference_mode
        self.gateway_timeout = status.request_timeout_seconds
        return status

    def gateway(self, prompt: GatewayRequest) -> GatewayResponse:
        return self.request("POST","/gateway",GatewayResponse,body=prompt)

    def history(self, query: HistoryQuery) -> RequestPage:
        return self.request("GET","/requests",RequestPage,query=query)

    def detail(self, request_id: UUID) -> RequestDetail:
        return self.request("GET",f"/requests/{request_id}",RequestDetail)

    def attempts(self, request_id: UUID) -> AttemptPage:
        return self.request("GET",f"/requests/{request_id}/attempts?limit=100",AttemptPage)

    def feedback(self, request_id: UUID) -> FeedbackRecord | None:
        try:
            return self.request("GET",f"/requests/{request_id}/feedback",FeedbackRecord)
        except APIError as exc:
            if exc.status == 404:
                return None
            raise

    def rate(self, request_id: UUID, feedback: FeedbackInput) -> FeedbackRecord:
        return self.request("PUT",f"/requests/{request_id}/feedback",FeedbackRecord,body=feedback)

    def summary(self, query: AnalyticsQuery) -> AnalyticsSummary:
        return self.request("GET","/analytics/summary",AnalyticsSummary,query=query)

    def models(self, query: AnalyticsQuery) -> AnalyticsModels:
        return self.request("GET","/analytics/models",AnalyticsModels,query=query)

    def timeseries(self, query: TimeseriesQuery) -> AnalyticsTimeseries:
        return self.request("GET","/analytics/timeseries",AnalyticsTimeseries,query=query)

    def costs(self, query: AnalyticsQuery) -> AnalyticsCosts:
        return self.request("GET","/analytics/costs",AnalyticsCosts,query=query)
