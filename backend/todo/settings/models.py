"""Settings schema. Every field has a safe default, and unknown fields are rejected.

Secrets (API keys) are NOT settings; see ``storage/secrets.py``.

``SCHEMA_VERSION`` is stored with the settings. When the shape changes, bump it and add a
migration in ``settings/migrate.py`` so existing users' saved settings keep loading.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = 1

_HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
# e.g. "Ctrl+Shift+K", "Tab", "Enter"
_KEYCHORD = re.compile(r"(?:(?:Ctrl|Alt|Shift|Meta)\+)*[A-Za-z0-9]+")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class Appearance(_Strict):
    theme: Literal["system", "light", "dark"] = "system"
    accent: str = "#4f6bed"
    density: Literal["compact", "comfortable", "spacious"] = "comfortable"
    font_family: Literal["system", "serif", "mono"] = "system"
    font_size_px: Annotated[int, Field(ge=10, le=28)] = 15

    @field_validator("accent")
    @classmethod
    def _accent_is_hex(cls, v: str) -> str:
        if not _HEX_COLOR.fullmatch(v):
            raise ValueError("accent must look like #rrggbb")
        return v.lower()


class Keybindings(_Strict):
    """Action name to key chord. Defaults match the README."""

    new_sibling: str = "Enter"
    indent: str = "Tab"
    outdent: str = "Shift+Tab"
    toggle_done: str = "Ctrl+Enter"
    next_tab: str = "Ctrl+Tab"
    prev_tab: str = "Ctrl+Shift+Tab"
    undo: str = "Ctrl+Z"
    redo: str = "Ctrl+Shift+Z"

    @field_validator("*")
    @classmethod
    def _valid_chord(cls, v: str) -> str:
        if not _KEYCHORD.fullmatch(v):
            raise ValueError(f"not a valid key chord: {v!r}")
        return v


class AIFeatures(_Strict):
    suggestions: bool = True
    effort_and_priority: bool = True
    plans: bool = True


AIModel = Literal["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]


class AISettings(_Strict):
    # Off until the user turns it on. Nothing leaves the device while this is False.
    enabled: bool = False
    provider: Literal["anthropic", "gemini", "openai", "custom"] = "anthropic"
    features: AIFeatures = Field(default_factory=AIFeatures)
    # Only models with a known price are selectable, so the spend cap is always meaningful.
    fast_model: AIModel = "claude-haiku-5-5"  # effort and priority estimates
    plan_model: AIModel = "claude-opus-5-5"  # breaking a task into steps
    # Below this confidence, an AI suggestion is not shown at all.
    min_confidence: Annotated[float, Field(ge=0.0, le=1.0)] = 0.6
    # 0 means no AI spending is allowed even when enabled.
    monthly_cap_usd: Annotated[float, Field(ge=0.0, le=10_000.0)] = 5.0


class Settings(_Strict):
    schema_version: Literal[1] = SCHEMA_VERSION
    appearance: Appearance = Field(default_factory=Appearance)
    keybindings: Keybindings = Field(default_factory=Keybindings)
    ai: AISettings = Field(default_factory=AISettings)
