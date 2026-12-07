import keyring
import pytest

from todo.storage import keystore


def test_create_returns_32_random_bytes_and_stores_hex(memory_keyring):
    key = keystore.create_key("svc", "acct")
    assert len(key) == 32
    assert memory_keyring.store[("svc", "acct")] == key.hex()


def test_keys_are_not_repeated(memory_keyring):
    a = keystore.create_key("svc", "a")
    b = keystore.create_key("svc", "b")
    assert a != b


def test_load_round_trips(memory_keyring):
    key = keystore.create_key("svc", "acct")
    assert keystore.load_key("svc", "acct") == key


def test_load_missing_raises_key_missing(memory_keyring):
    with pytest.raises(keystore.KeyMissingError):
        keystore.load_key("svc", "nope")


def test_create_refuses_to_overwrite(memory_keyring):
    original = keystore.create_key("svc", "acct")
    with pytest.raises(keystore.KeystoreError, match="refusing to overwrite"):
        keystore.create_key("svc", "acct")
    assert keystore.load_key("svc", "acct") == original


@pytest.mark.parametrize("bad", ["", "zz" * 32, "ab" * 31, "AB" * 32, "ab" * 33])
def test_malformed_stored_key_is_rejected_without_echoing_it(memory_keyring, bad):
    memory_keyring.store[("svc", "acct")] = bad
    with pytest.raises(keystore.KeystoreError) as info:
        keystore.load_key("svc", "acct")
    assert bad not in str(info.value) or bad == ""


def test_backend_failure_becomes_keystore_error(memory_keyring, monkeypatch):
    def boom(*_a):
        raise keyring.errors.KeyringError("locked")

    monkeypatch.setattr(memory_keyring, "get_password", boom)
    with pytest.raises(keystore.KeystoreError):
        keystore.load_key("svc", "acct")


def test_delete_is_idempotent(memory_keyring):
    keystore.create_key("svc", "acct")
    keystore.delete_key("svc", "acct")
    keystore.delete_key("svc", "acct")  # second call must not raise
    with pytest.raises(keystore.KeyMissingError):
        keystore.load_key("svc", "acct")


@pytest.mark.credential_manager
def test_real_windows_credential_manager_round_trip():
    """Uses the real store with a throwaway entry, removed afterwards."""
    service, account = "tasktree-test", "pytest-throwaway"
    keystore.delete_key(service, account)
    try:
        key = keystore.create_key(service, account)
        assert keystore.load_key(service, account) == key
    finally:
        keystore.delete_key(service, account)
