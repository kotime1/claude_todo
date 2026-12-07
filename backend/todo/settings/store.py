"""Load and save settings in the encrypted database."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from pydantic import ValidationError

from ..storage.db import Connection
from .models import SCHEMA_VERSION, Settings

_KEY = "settings"


def _migrate(raw: object) -> dict:
    """Upgrade stored settings to the current shape. Add one step per schema bump."""
    if not isinstance(raw, dict):
        raise ValueError("Stored settings are not an object.")
    version = raw.get("schema_version", 1)
    if not isinstance(version, int) or version > SCHEMA_VERSION:
        raise ValueError(f"Settings are from a newer app version (v{version}).")
    # if version < 2: raw = _v1_to_v2(raw); version = 2
    return raw


def load_settings(conn: Connection) -> Settings:
    """Return saved settings, or defaults if none are saved or the saved copy is unusable.

    A damaged settings row must never stop the app from starting, so a bad row falls back
    to defaults. The bad row is left in place (not overwritten) until the user next saves.
    """
    row = conn.execute("SELECT value_json FROM settings WHERE key = ?", (_KEY,)).fetchone()
    if row is None:
        return Settings()
    try:
        return Settings.model_validate(_migrate(json.loads(row[0])))
    except (ValueError, ValidationError):
        return Settings()


def save_settings(conn: Connection, settings: Settings) -> None:
    # Re-validate so a model mutated in memory cannot be saved in an invalid state.
    checked = Settings.model_validate(settings.model_dump())
    conn.execute(
        "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, "
        "updated_at = excluded.updated_at",
        (_KEY, checked.model_dump_json(), datetime.now(UTC).isoformat()),
    )
