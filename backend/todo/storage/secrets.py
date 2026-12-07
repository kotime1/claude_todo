"""Write-only secret storage (API keys, OAuth tokens).

The database is already encrypted as a whole. On top of that, this module's public surface
is deliberately one-way for anything UI-facing:

* ``set_secret`` / ``delete_secret`` / ``describe_secrets`` are safe to expose to the UI.
  ``describe_secrets`` returns only a masked hint, never the value.
* ``get_secret`` returns the real value and is for backend code (AI providers,
  integrations) only. It must never be registered on the UI bridge.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from .db import Connection

# Known secret names. Unknown names are rejected so a bug cannot create stray entries.
KNOWN_SECRETS = frozenset(
    {
        "anthropic_api_key",
        "gemini_api_key",
        "openai_api_key",
        "ica_api_key",
        "google_oauth_token",
        "slack_app_token",
        "slack_bot_token",
    }
)

MAX_SECRET_LENGTH = 8192
_CONTROL_OR_SPACE = re.compile(r"[\x00-\x20\x7f]")


class SecretError(ValueError):
    pass


def _check_name(name: str) -> None:
    if name not in KNOWN_SECRETS:
        raise SecretError(f"Unknown secret name: {name!r}")


def mask(value: str) -> str:
    """A hint safe to show: enough to recognise a key, far too little to use it."""
    if len(value) <= 8:
        return "•" * 8
    return f"{value[:3]}…••••{value[-4:]}"


def set_secret(conn: Connection, name: str, value: str) -> None:
    _check_name(name)
    value = value.strip()
    if not value:
        raise SecretError("A secret cannot be empty.")
    if len(value) > MAX_SECRET_LENGTH:
        raise SecretError("That value is too long to be a key.")
    if _CONTROL_OR_SPACE.search(value):
        # Catches pasted newlines and stray spaces, a common cause of confusing 401 errors.
        raise SecretError("A key cannot contain spaces or control characters.")
    now = datetime.now(UTC).isoformat()
    conn.execute(
        "INSERT INTO secrets (name, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(name) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (name, value, now),
    )


def delete_secret(conn: Connection, name: str) -> bool:
    _check_name(name)
    return conn.execute("DELETE FROM secrets WHERE name = ?", (name,)).rowcount > 0


def describe_secrets(conn: Connection) -> dict[str, str | None]:
    """Masked view of every known secret; ``None`` means not set. Safe for the UI."""
    found = {row[0]: row[1] for row in conn.execute("SELECT name, value FROM secrets")}
    return {name: (mask(found[name]) if name in found else None) for name in sorted(KNOWN_SECRETS)}


def get_secret(conn: Connection, name: str) -> str | None:
    """Real value. Backend use only; never expose through the UI bridge."""
    _check_name(name)
    row = conn.execute("SELECT value FROM secrets WHERE name = ?", (name,)).fetchone()
    return row[0] if row else None
