"""Explicit local model identities and generation settings for the real gateway."""
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Tag = Annotated[str, StringConstraints(pattern=r"^\S+:[^\s/:]+$", max_length=256)]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
Digest = Annotated[str, StringConstraints(pattern=r"^(sha256:)?[0-9a-f]{64}$")]


class ModelEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    id: Identifier
    tag: Tag
    enabled: bool = True
    expected_digest: Digest | None = None
    context_tokens: int = Field(default=2048, ge=1)
    output_tokens: int = Field(default=256, ge=1)
    timeout_seconds: float = Field(default=180, gt=0, le=1800)
    resource_rank: int = Field(ge=0)
    temperature: float = Field(default=0, ge=0)
    keep_alive: int = Field(default=0, ge=0)
    cpu_only: bool = True
    pricing_reference: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def check_settings(self):
        if self.output_tokens > self.context_tokens:
            raise ValueError("Output budget cannot exceed the context window")
        if self.tag.endswith(":latest"):
            raise ValueError("Configure an explicit versioned tag")
        return self


class ModelRegistry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    models: list[ModelEntry] = Field(min_length=1, max_length=100)
    small_id: Identifier
    strong_id: Identifier
    fallback_id: Identifier | None = None

    @model_validator(mode="after")
    def check_registry(self):
        if len({m.id for m in self.models}) != len(self.models) or len({m.tag for m in self.models}) != len(self.models):
            raise ValueError("Duplicate model identifiers or tags")
        enabled = {m.id: m for m in self.models if m.enabled}
        if not {self.small_id, self.strong_id} <= enabled.keys():
            raise ValueError("Routing slots must refer to enabled models")
        if enabled[self.strong_id].resource_rank < enabled[self.small_id].resource_rank:
            raise ValueError("The stronger slot must not have a lower resource rank")
        if self.fallback_id is not None and (self.fallback_id not in enabled or
                enabled[self.fallback_id].resource_rank <= enabled[self.small_id].resource_rank):
            raise ValueError("Fallback must refer to an enabled higher-ranked model")
        return self

    def entry(self, identifier: str) -> ModelEntry:
        return next(model for model in self.models if model.id == identifier)
