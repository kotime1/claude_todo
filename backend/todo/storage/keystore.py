"""Master-key management.

One random 256-bit key encrypts the whole database. It is kept in the OS credential
store (Windows Credential Manager, which is protected by DPAPI and bound to the Windows
login). The user never sees or types it.

Rules enforced here:
* The key is generated from ``secrets.token_bytes`` and never derived from user input.
* A missing key is only ever created explicitly (``create=True``). If a database already
  exists and its key is gone, the caller must fail loudly instead of making a new key,
  because a new key could never open the old data.
"""

from __future__ import annotations

import re
import secrets

import keyring
from keyring.errors import KeyringError

KEY_BYTES = 32
DEFAULT_SERVICE = "tasktree"
DEFAULT_ACCOUNT = "database-master-key"

_HEX_KEY = re.compile(r"[0-9a-f]{64}")


class KeystoreError(Exception):
    """The credential store failed or holds something unusable."""


class KeyMissingError(KeystoreError):
    """No key is stored, and the caller did not ask for one to be created."""


def _read(service: str, account: str) -> str | None:
    try:
        return keyring.get_password(service, account)
    except KeyringError as exc:
        raise KeystoreError("Could not read the credential store.") from exc


def load_key(service: str = DEFAULT_SERVICE, account: str = DEFAULT_ACCOUNT) -> bytes:
    """Return the stored key, or raise ``KeyMissingError``."""
    stored = _read(service, account)
    if stored is None:
        raise KeyMissingError("No database key is stored in the credential store.")
    if not _HEX_KEY.fullmatch(stored):
        # Do not echo the stored value: it may be a damaged copy of a real key.
        raise KeystoreError("The stored database key is malformed.")
    return bytes.fromhex(stored)


def create_key(service: str = DEFAULT_SERVICE, account: str = DEFAULT_ACCOUNT) -> bytes:
    """Generate and store a new key. Refuses to overwrite an existing entry."""
    if _read(service, account) is not None:
        raise KeystoreError("A key is already stored; refusing to overwrite it.")
    key = secrets.token_bytes(KEY_BYTES)
    try:
        keyring.set_password(service, account, key.hex())
    except KeyringError as exc:
        raise KeystoreError("Could not write to the credential store.") from exc
    # Read it back: a key that was not really saved means unrecoverable data later.
    if load_key(service, account) != key:
        raise KeystoreError("The credential store did not return the key that was saved.")
    return key


def delete_key(service: str = DEFAULT_SERVICE, account: str = DEFAULT_ACCOUNT) -> None:
    """Remove the key. Only for tests and explicit user-initiated resets."""
    try:
        keyring.delete_password(service, account)
    except keyring.errors.PasswordDeleteError:
        pass
    except KeyringError as exc:
        raise KeystoreError("Could not delete from the credential store.") from exc
