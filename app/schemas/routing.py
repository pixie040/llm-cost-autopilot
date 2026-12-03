from pydantic import BaseModel

from app.config import ModelName
from app.schemas.prediction import ComplexityTier


class RoutingDecision(BaseModel):
    selected_model: ModelName
    tier: ComplexityTier
    reason: str
