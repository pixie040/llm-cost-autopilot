from enum import StrEnum

from pydantic import BaseModel, Field


class ComplexityTier(StrEnum):
    SIMPLE = "simple"
    MEDIUM = "medium"
    COMPLEX = "complex"


class Prediction(BaseModel):
    tier: ComplexityTier
    confidence: float = Field(ge=0, le=1)
