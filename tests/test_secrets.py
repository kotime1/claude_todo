import pytest

from todo.storage.secrets import (
    SecretError,
    delete_secret,
    describe_secrets,
    get_secret,
    mask,
    set_secret,
)

KEY = "sk-ant-api03-ABCDEFGHIJKLMNOP-1a2b"


def test_round_trip_for_backend(conn):
    set_secret(conn, "anthropic_api_key", KEY)
    assert get_secret(conn, "anthropic_api_key") == KEY


def test_describe_never_contains_the_value(conn):
    set_secret(conn, "anthropic_api_key", KEY)
    view = describe_secrets(conn)
    assert view["anthropic_api_key"] is not None
    assert KEY not in repr(view)
    assert view["anthropic_api_key"].endswith("1a2b")
    assert view["openai_api_key"] is None


def test_mask_hides_short_values_entirely():
    assert "abc" not in mask("abc")
    assert mask("12345678") == "•" * 8


def test_unknown_name_is_rejected(conn):
    with pytest.raises(SecretError):
        set_secret(conn, "made_up", "value")
    with pytest.raises(SecretError):
        get_secret(conn, "made_up")


@pytest.mark.parametrize("bad", ["", "   ", "has space", "new\nline", "tab\tchar", "x" * 9000])
def test_bad_values_are_rejected(conn, bad):
    with pytest.raises(SecretError):
        set_secret(conn, "openai_api_key", bad)
    assert get_secret(conn, "openai_api_key") is None


def test_surrounding_whitespace_is_trimmed(conn):
    set_secret(conn, "openai_api_key", f"  {KEY}\n")
    assert get_secret(conn, "openai_api_key") == KEY


def test_overwrite_and_delete(conn):
    set_secret(conn, "gemini_api_key", "first-value-1234")
    set_secret(conn, "gemini_api_key", "second-value-5678")
    assert get_secret(conn, "gemini_api_key") == "second-value-5678"
    assert delete_secret(conn, "gemini_api_key") is True
    assert delete_secret(conn, "gemini_api_key") is False
    assert get_secret(conn, "gemini_api_key") is None


def test_secret_is_encrypted_on_disk(tmp_path, memory_keyring):
    from todo.storage import open_store

    c = open_store(tmp_path)
    set_secret(c, "anthropic_api_key", KEY)
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    c.close()
    data = b"".join(p.read_bytes() for p in tmp_path.glob("tasktree.db*"))
    assert KEY.encode() not in data
