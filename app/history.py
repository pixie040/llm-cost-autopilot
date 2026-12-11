"""Local, read-only FastAPI history routes."""
from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.database import PersistenceError
from app.history_repository import HistoryRepository
from app.schemas.history import (
    AttemptPage, AttemptSummary, HistoryPageQuery, HistoryQuery, RequestDetail, RequestPage, RequestSummary,
)

router = APIRouter(prefix="/requests", tags=["Request history"],
                   responses={503: {"description": "History storage unavailable"}})


def get_history_repository(request: Request) -> Iterator[HistoryRepository]:
    try:
        yield HistoryRepository(request.app.state.gateway_repository.database)
    except PersistenceError as exc:
        raise HTTPException(503, "History storage unavailable") from exc


def next_offset(page: HistoryPageQuery, count: int) -> int | None:
    following = page.offset + page.limit
    if count > page.limit and following <= 10_000:
        return following
    return None


@router.get("", response_model=RequestPage, summary="List recent gateway requests")
def list_requests(query: Annotated[HistoryQuery, Query()],
                  repository: Annotated[HistoryRepository, Depends(get_history_repository)]) -> RequestPage:
    rows = repository.list_requests(query)
    return RequestPage(items=[RequestSummary.model_validate(row) for row in rows[:query.limit]],
                       limit=query.limit, offset=query.offset, next_offset=next_offset(query, len(rows)))


@router.get("/{request_id}", response_model=RequestDetail, summary="Read gateway request metadata",
            responses={404: {"description": "Request not found"}})
def request_detail(request_id: UUID,
                   repository: Annotated[HistoryRepository, Depends(get_history_repository)]) -> RequestDetail:
    row = repository.get_detail(request_id)
    if row is None:
        raise HTTPException(404, "Request not found")
    return RequestDetail.model_validate(row)


@router.get("/{request_id}/attempts", response_model=AttemptPage, summary="List attempts in execution order",
            responses={404: {"description": "Request not found"}})
def attempt_history(request_id: UUID, page: Annotated[HistoryPageQuery, Query()],
                    repository: Annotated[HistoryRepository, Depends(get_history_repository)]) -> AttemptPage:
    rows = repository.list_attempts(request_id, page)
    if rows is None:
        raise HTTPException(404, "Request not found")
    return AttemptPage(request_id=request_id, limit=page.limit, offset=page.offset,
                       next_offset=next_offset(page, len(rows)),
                       items=[AttemptSummary.model_validate(row) for row in rows[:page.limit]])
