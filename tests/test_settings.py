import json

import pytest
from pydantic import ValidationError

from todo.settings import Settings, load_settings, save_settings


def test_defaults_are_safe():
    s = Settings()
    assert s.ai.enabled is False  # nothing leaves the device until the user opts in
    assert s.schema_version == 1


def test_fresh_database_returns_defaults(conn):
    assert load_settings(conn) == Settings()


def test_save_and_load_round_trip(conn):
    s = Settings()
    s.appearance.theme = "dark"
    s.appearance.accent = "#AA00FF"
    s.ai.enabled = True
    save_settings(conn, s)
    loaded = load_settings(conn)
    assert loaded.appearance.theme == "dark"
    assert loaded.appearance.accent == "#aa00ff"
    assert loaded.ai.enabled is True


def test_saving_twice_overwrites(conn):
    s = Settings()
    save_settings(conn, s)
    s.appearance.density = "compact"
    save_settings(conn, s)
    assert conn.execute("SELECT count(*) FROM settings").fetchone()[0] == 1
    assert load_settings(conn).appearance.density == "compact"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda s: setattr(s.appearance, "accent", "red"),
        lambda s: setattr(s.appearance, "font_size_px", 3),
        lambda s: setattr(s.appearance, "theme", "neon"),
        lambda s: setattr(s.ai, "min_confidence", 1.5),
        lambda s: setattr(s.ai, "monthly_cap_usd", -1),
        lambda s: setattr(s.keybindings, "indent", "Ctrl+"),
    ],
)
def test_invalid_values_are_rejected(mutate):
    with pytest.raises(ValidationError):
        mutate(Settings())


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        Settings.model_validate({"appearance": {"theme": "dark", "surprise": 1}})


def test_api_keys_are_not_a_settings_field():
    with pytest.raises(ValidationError):
        Settings.model_validate({"ai": {"anthropic_api_key": "sk-leak"}})


@pytest.mark.parametrize(
    "stored",
    ["not json at all", "[]", '{"schema_version": 99}', '{"appearance": {"theme": "neon"}}'],
)
def test_damaged_row_falls_back_to_defaults_and_is_left_alone(conn, stored):
    conn.execute(
        "INSERT INTO settings (key, value_json, updated_at) VALUES ('settings', ?, 't')",
        (stored,),
    )
    assert load_settings(conn) == Settings()
    assert conn.execute("SELECT value_json FROM settings").fetchone()[0] == stored


def test_saved_json_contains_no_secrets(conn):
    save_settings(conn, Settings())
    raw = conn.execute("SELECT value_json FROM settings").fetchone()[0]
    assert "key" not in json.loads(raw).get("ai", {})
