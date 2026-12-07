import pytest

from todo.ai import gate
from todo.settings.models import AISettings


def ai(**kw):
    s = AISettings()
    s.enabled = kw.pop("enabled", True)
    for k, v in kw.items():
        setattr(s.features, k, v)
    return s


# ---------------------------------------------------------------- switches


def test_ai_is_off_by_default():
    with pytest.raises(gate.AIDisabled):
        gate.check_feature(AISettings(), "plans", tab_policy="inherit")


def test_each_feature_can_be_switched_off_separately():
    s = ai(plans=False)
    gate.check_feature(s, "effort_and_priority", tab_policy="inherit")
    with pytest.raises(gate.AIDisabled):
        gate.check_feature(s, "plans", tab_policy="inherit")


def test_never_send_tab_is_refused_even_with_everything_on():
    with pytest.raises(gate.TabBlocked):
        gate.check_feature(ai(), "plans", tab_policy="never")


def test_other_providers_are_not_available_yet():
    s = ai()
    s.provider = "openai"
    with pytest.raises(gate.AIDisabled):
        gate.check_feature(s, "plans", tab_policy="inherit")


# ---------------------------------------------------------------- trivial tasks


@pytest.mark.parametrize("text", ["buy milk", "call mom", "milk", "", "   ", "email Sam"])
def test_trivial_tasks_never_reach_a_model(text):
    with pytest.raises(gate.Skipped):
        gate.check_text(text, require_nontrivial=True)


def test_longer_tasks_pass():
    assert gate.check_text("  write the quarterly report  ", require_nontrivial=True) == (
        "write the quarterly report"
    )


def test_text_is_capped():
    out = gate.check_text("word " * 5000, require_nontrivial=True)
    assert len(out) <= gate.MAX_PROMPT_CHARS


# ---------------------------------------------------------------- secrets


@pytest.mark.parametrize(
    "text",
    [
        "use key sk-ant-api03-abcdefghijklmnopqrstuvwxyz to call the api",
        "my token is ghp_abcdefghijklmnopqrstuvwxyz0123456789",
        "slack xoxb-1234567890-abcdefghij",
        "AKIAIOSFODNN7EXAMPLE rotate this",
        "password: hunter2hunter2",
        "api_key=abcdef123456",
        "-----BEGIN RSA PRIVATE KEY----- paste",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dBjftJeZ4CVPmB92K27uhbUJU1p1r",
        "hash 5d41402abc4b2a76b9719d911017c592a1b2c3d4e5f6 please check",
        "AIzaSyA1234567890abcdefghijklmnopqrstuv in the config",
    ],
)
def test_text_that_looks_like_a_secret_is_blocked(text):
    with pytest.raises(gate.SecretBlocked):
        gate.check_text(text, require_nontrivial=True)


@pytest.mark.parametrize(
    "text",
    [
        "write the quarterly planning document for the team",
        "rotate the keys on the server this week",
        "reset my password on the bank website",
        "order a new keyboard and mouse for the office",
    ],
)
def test_ordinary_text_mentioning_keys_or_passwords_is_not_blocked(text):
    assert gate.check_text(text, require_nontrivial=True)


# ---------------------------------------------------------------- plan button hint


@pytest.mark.parametrize(
    "text",
    [
        "plan the team offsite",
        "launch the newsletter",
        "organize the garage and sell the old bikes",
        "figure out what to do about the leaking roof before winter",
    ],
)
def test_complex_looking_tasks_get_the_plan_hint(text):
    assert gate.seems_complex(text)


@pytest.mark.parametrize("text", ["buy milk", "call mom", "pay rent", "water plants"])
def test_simple_tasks_do_not(text):
    assert not gate.seems_complex(text)
