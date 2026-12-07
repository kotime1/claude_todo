"""The gate: decides, before anything leaves the device, whether an AI call may happen.

The order matters. Cheap, local, privacy-first checks come first, so a refused call has cost
nothing and sent nothing:

  1. AI switched on, and this feature switched on        -> else AIDisabled
  2. The tab is not marked "never send to AI"            -> else TabBlocked
  3. The text is worth a call (not trivial)              -> else Skipped
  4. The text does not look like a pasted secret         -> else SecretBlocked
  5. The monthly cap has room for the worst case         -> else CapReached  (done in service)

Each failure carries a stable ``code`` for the UI and a plain message.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..settings.models import AISettings

MAX_PROMPT_CHARS = 4000

# Words that suggest a task is bigger than one step. Used only to *offer* a plan, never to
# trigger one: the user always asks.
_PLANNING_VERBS = frozenset(
    {
        "plan", "organize", "organise", "launch", "prepare", "set up", "setup", "build",
        "create", "design", "write", "research", "migrate", "implement", "redesign",
        "overhaul", "arrange", "coordinate", "develop", "draft", "learn", "renovate",
        "move", "onboard", "audit", "review",
    }
)  # fmt: skip

# Tasks this short and plain are not worth a call. "buy milk" must never reach a model.
_TRIVIAL_MAX_WORDS = 2

# Shapes that look like credentials. Deliberately broad: a false alarm costs the user one
# skipped suggestion, a miss sends a secret to a third party.
_SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),  # Anthropic / OpenAI style keys
    re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"),  # Google API keys
    re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"),  # Slack tokens
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),  # GitHub tokens
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),  # AWS access key ids
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),  # JWT
    re.compile(r"(?i)\b(password|passwd|secret|api[_ -]?key|token)\s*[:=]\s*\S{6,}"),
    re.compile(r"\b[A-Fa-f0-9]{40,}\b"),  # long hex blobs
    re.compile(r"\b[A-Za-z0-9+/_\-]{40,}={0,2}(?![A-Za-z0-9+/])"),  # long opaque tokens
)


class GateRefusal(Exception):
    """A call was not made. Nothing was sent."""

    code = "refused"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class AIDisabled(GateRefusal):
    code = "disabled"


class TabBlocked(GateRefusal):
    code = "tab_blocked"


class Skipped(GateRefusal):
    code = "skipped"


class SecretBlocked(GateRefusal):
    code = "secret_blocked"


class CapReached(GateRefusal):
    code = "cap_reached"


class NoKey(GateRefusal):
    code = "no_key"


@dataclass(frozen=True)
class Verdict:
    complex: bool  # worth offering a plan


def looks_like_secret(text: str) -> bool:
    return any(p.search(text) for p in _SECRET_PATTERNS)


def words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9']+", text.lower())


def is_trivial(text: str) -> bool:
    return len(words(text)) <= _TRIVIAL_MAX_WORDS


def seems_complex(text: str) -> bool:
    """A cheap local guess, used only to decide whether to *show* the plan button."""
    ws = words(text)
    if len(ws) >= 8:
        return True
    lowered = " ".join(ws)
    return len(ws) >= 3 and any(v in lowered for v in _PLANNING_VERBS)


def check_feature(ai: AISettings, feature: str, *, tab_policy: str) -> None:
    """Steps 1 and 2: pure settings checks."""
    if not ai.enabled:
        raise AIDisabled("AI is turned off.")
    if ai.provider != "anthropic":
        raise AIDisabled("That AI provider is not available yet.")
    if not getattr(ai.features, feature):
        raise AIDisabled("That AI feature is turned off.")
    if tab_policy == "never":
        raise TabBlocked("This tab is set to never send anything to AI.")


def check_text(text: str, *, require_nontrivial: bool) -> str:
    """Steps 3 and 4. Returns the text to send, trimmed and capped."""
    cleaned = text.strip()
    # Secrets are checked first, on the full text, whatever its length: a short "password: x"
    # must be reported as a secret and never fall through as merely "too short".
    if looks_like_secret(cleaned):
        raise SecretBlocked("That text looks like a password or key, so it was not sent.")
    if require_nontrivial and is_trivial(cleaned):
        raise Skipped("That task is too short to need AI.")
    # The secret scan above ran on everything. Cut afterwards, so nothing is hidden past the cap.
    return cleaned[:MAX_PROMPT_CHARS]
