"""Feedback is a user opinion about one returned gateway answer."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class FeedbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rating: Literal["helpful", "unhelpful"]
    comment: str | None = Field(default=None, strict=True, max_length=1000)

    @field_validator("comment")
    @classmethod
    def reject_blank_comment(cls, value: str | None) -> str | None:
        if value is not None and (not value.strip() or "\0" in value):
            raise ValueError("Comment must contain non-whitespace text and no null characters")
        return value


class FeedbackRecord(BaseModel):
    request_id: UUID
    attempt_id: int
    attempt_number: int
    model: str
    simulated: bool
    rating: Literal["helpful", "unhelpful"]
    has_comment: bool
    created_at: datetime
    updated_at: datetime
    source: Literal["user_feedback"] = "user_feedback"
