"""The one interface every AI vendor sits behind.

Features call ``generate_structured`` and never learn which vendor answered. Adding Gemini or
OpenAI later means writing another class here, with no change to any feature.

Rules every provider must follow:
* Output is untrusted. A provider returns parsed data; the *feature* validates it again.
* Errors are mapped to ``ProviderError`` with a short, safe message. Never include the key,
  the request text or the raw response in an error.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol

Effort = Literal["low", "medium", "high"]


class ProviderError(Exception):
    """A provider call failed. ``message`` is safe to show to the user."""

    def __init__(self, message: str, *, kind: str = "error", retryable: bool = False):
        super().__init__(message)
        self.message = message
        self.kind = kind  # auth | rate_limit | refused | network | server | invalid | error
        self.retryable = retryable


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class StructuredResult:
    data: Any  # parsed JSON, not yet trusted
    usage: Usage
    model: str
    request_id: str | None = None


class AIProvider(Protocol):
    name: str

    def generate_structured(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        max_tokens: int,
        effort: Effort = "low",
    ) -> StructuredResult: ...
