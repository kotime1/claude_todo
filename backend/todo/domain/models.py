"""Validated inputs for domain operations. Unknown fields are rejected."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_TEXT = 2000
MAX_NAME = 80
MAX_DEPTH = 12

_HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
_DUE = re.compile(r"\d{4}-\d{2}-\d{2}")
# C0 control characters (including newline and tab) and DEL. Items are single-line.
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def clean_text(value: str, *, limit: int) -> str:
    cleaned = _CONTROL.sub(" ", value)
    if len(cleaned) > limit:
        raise ValueError(f"Text is too long (limit {limit} characters).")
    return cleaned


class NodePatch(_Strict):
    """Fields of an item the user may change. Only the fields present are applied."""

    text: str | None = None
    kind: Literal["check", "bullet"] | None = None
    # ``None`` here means "not part of this patch"; use clear_* to remove a value.
    user_priority: Annotated[int, Field(ge=1, le=4)] | None = None
    user_effort_min: Annotated[int, Field(ge=0, le=60 * 24 * 30)] | None = None
    user_due: str | None = None
    clear: list[Literal["user_priority", "user_effort_min", "user_due"]] = Field(
        default_factory=list
    )

    @field_validator("text")
    @classmethod
    def _text(cls, v: str | None) -> str | None:
        return None if v is None else clean_text(v, limit=MAX_TEXT)

    @field_validator("user_due")
    @classmethod
    def _due(cls, v: str | None) -> str | None:
        if v is not None and not _DUE.fullmatch(v):
            raise ValueError("due must look like YYYY-MM-DD")
        return v


class ListPatch(_Strict):
    name: str | None = None
    color: str | None = None
    icon: Annotated[str, Field(max_length=8)] | None = None
    archived: bool | None = None
    ai_policy: Literal["inherit", "never"] | None = None
    clear: list[Literal["color", "icon"]] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = clean_text(v, limit=MAX_NAME).strip()
        if not cleaned:
            raise ValueError("A tab needs a name.")
        return cleaned

    @field_validator("color")
    @classmethod
    def _color(cls, v: str | None) -> str | None:
        if v is not None and not _HEX_COLOR.fullmatch(v):
            raise ValueError("color must look like #rrggbb")
        return None if v is None else v.lower()
