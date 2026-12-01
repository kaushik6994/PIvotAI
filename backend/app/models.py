"""Validated public API models. Documents and model output are always untrusted."""
from __future__ import annotations

from typing import Literal

import regex
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_TEXT_CHARS = 200_000
RuleKind = Literal["required_text", "forbidden_text", "min_words", "required_section", "pattern", "ai_review"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Rule(StrictModel):
    id: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    kind: RuleKind
    value: str = Field(min_length=1, max_length=2000)
    weight: int = Field(ge=1, le=100, strict=True)
    critical: bool = False
    enabled: bool = True

    @field_validator("name", "value")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Must not be blank.")
        return value.strip()

    @model_validator(mode="after")
    def valid_rule(self) -> "Rule":
        if self.kind == "min_words":
            if not self.value.isdecimal() or not 1 <= int(self.value) <= 30_000:
                raise ValueError("Minimum words must be a whole number between 1 and 30,000.")
        if self.kind == "pattern":
            if len(self.value) > 500:
                raise ValueError("Patterns may contain at most 500 characters.")
            try:
                regex.compile(self.value, regex.IGNORECASE | regex.MULTILINE)
            except regex.error as exc:
                raise ValueError("The pattern is not a valid regular expression.") from exc
        return self


class PolicyInput(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    threshold: int = Field(ge=1, le=100, strict=True)
    rules: list[Rule] = Field(min_length=1, max_length=50)

    @field_validator("name")
    @classmethod
    def valid_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Policy name must not be blank.")
        return value.strip()

    @model_validator(mode="after")
    def valid_rules(self) -> "PolicyInput":
        if not any(rule.enabled for rule in self.rules):
            raise ValueError("Enable at least one rule.")
        ids = [rule.id for rule in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("Every rule must have a unique ID.")
        return self


class DocumentInput(StrictModel):
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)

    @field_validator("title", "text")
    @classmethod
    def useful_text(cls, value: str) -> str:
        value = value.replace("\x00", "").strip()
        if not value:
            raise ValueError("Text must not be empty.")
        return value


class DocumentUpdate(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)

    @field_validator("title", "text")
    @classmethod
    def useful_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.replace("\x00", "").strip()
        if not value:
            raise ValueError("Text must not be empty.")
        return value


class SuggestInput(StrictModel):
    use_ai: bool = True


class RulebookTextInput(StrictModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)

    @field_validator("text")
    @classmethod
    def useful_text(cls, value: str) -> str:
        value = value.replace("\x00", "").strip()
        if not value:
            raise ValueError("The rules document must not be empty.")
        return value


class RulebookActivationInput(StrictModel):
    draft_id: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")


class SearchInput(StrictModel):
    query: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=5, ge=1, le=10)

    @field_validator("query")
    @classmethod
    def useful_query(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Enter a search query.")
        return value.strip()
