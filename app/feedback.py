"""Local feedback API. These endpoints depend only on SQLite and settings."""
from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from app.database import PersistenceError
from app.feedback_repository import FeedbackIneligible, FeedbackNotFound, FeedbackRepository
from app.schemas.feedback import FeedbackInput, FeedbackRecord

class FeedbackRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handler = super().get_route_handler()

        async def without_submitted_values(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError as exc:
                # Some default errors contain the complete submitted body.
                detail = [{"loc": error["loc"], "type": error["type"], "msg": error["msg"]}
                          for error in exc.errors()]
                raise HTTPException(422, detail=detail) from exc

        return without_submitted_values


router = APIRouter(prefix="/requests/{request_id}/feedback", tags=["User feedback"], route_class=FeedbackRoute,
                   responses={503: {"description": "Feedback storage unavailable"}})


def get_feedback_repository(request: Request) -> FeedbackRepository:
    return FeedbackRepository(request.app.state.gateway_repository.database)


@router.put("", response_model=FeedbackRecord, summary="Create or replace feedback about the returned answer",
            responses={201: {"model": FeedbackRecord, "description": "Feedback created"},
                       404: {"description": "Request not found"},
                       409: {"description": "Returned attempt could not be uniquely identified"},
                       422: {"description": "Invalid input or comment storage disabled"}})
def put_feedback(request_id: UUID, feedback: FeedbackInput, request: Request, response: Response,
                 repository: Annotated[FeedbackRepository, Depends(get_feedback_repository)]) -> FeedbackRecord:
    if feedback.comment is not None and not request.app.state.settings.gateway_store_feedback_comments:
        raise HTTPException(422, "Feedback comment storage is disabled")
    try:
        saved, created = repository.save(request_id, feedback)
    except FeedbackNotFound as exc:
        raise HTTPException(404, "Request not found") from exc
    except FeedbackIneligible as exc:
        raise HTTPException(409, "Returned attempt could not be uniquely identified") from exc
    except PersistenceError as exc:
        raise HTTPException(503, "Feedback storage unavailable") from exc
    response.status_code = 201 if created else 200
    return saved


@router.get("", response_model=FeedbackRecord, summary="Read feedback metadata",
            responses={404: {"description": "Feedback not found"}})
def get_feedback(request_id: UUID,
                 repository: Annotated[FeedbackRepository, Depends(get_feedback_repository)]) -> FeedbackRecord:
    try:
        saved = repository.get(request_id)
    except PersistenceError as exc:
        raise HTTPException(503, "Feedback storage unavailable") from exc
    if saved is None:
        raise HTTPException(404, "Feedback not found")
    return saved
