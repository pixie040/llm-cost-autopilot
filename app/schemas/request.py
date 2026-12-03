from pydantic import BaseModel, Field, field_validator

MAX_PROMPT_LENGTH = 8000


class PromptRequest(BaseModel):
    prompt: str = Field(strict=True, min_length=1, max_length=MAX_PROMPT_LENGTH)

    @field_validator("prompt")
    @classmethod
    def reject_blank_prompt(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Prompt must contain non-whitespace characters")
        return value
