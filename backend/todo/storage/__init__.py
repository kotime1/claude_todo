"""Encrypted storage: key management, database, migrations, secrets."""

from __future__ import annotations

from pathlib import Path

from platformdirs import user_data_path

from . import keystore
from .db import Connection, DatabaseError, migrate, open_encrypted

DB_FILENAME = "tasktree.db"


class StartupError(Exception):
    """Startup cannot safely continue. The message is safe to show to the user."""


def default_data_dir() -> Path:
    return user_data_path("tasktree", appauthor=False, ensure_exists=True)


def open_store(
    data_dir: Path | None = None,
    *,
    key_service: str = keystore.DEFAULT_SERVICE,
    key_account: str = keystore.DEFAULT_ACCOUNT,
    check_same_thread: bool = True,
) -> Connection:
    """Open the app database, creating the key and database on first run.

    The four cases:
      database + key     -> open it
      neither            -> first run: create the key, then the database
      key only           -> reuse the key (an earlier first run was interrupted)
      database, no key   -> STOP. A new key could never open the old file, and silently
                            starting empty would look like data loss. Tell the user.
    """
    db_path = (data_dir or default_data_dir()) / DB_FILENAME
    db_exists = db_path.exists()

    try:
        try:
            key = keystore.load_key(key_service, key_account)
        except keystore.KeyMissingError:
            if db_exists:
                raise StartupError(
                    "The encryption key for your data was not found in Windows Credential "
                    "Manager, so the database cannot be opened. If you restored your "
                    "profile or changed Windows accounts, restore the key or the original "
                    f"account. Your data file has not been changed: {db_path}"
                ) from None
            key = keystore.create_key(key_service, key_account)

        conn = open_encrypted(db_path, key, check_same_thread=check_same_thread)
    except keystore.KeystoreError as exc:
        raise StartupError(f"The credential store is not usable: {exc}") from exc
    except DatabaseError as exc:
        raise StartupError(str(exc)) from exc

    try:
        migrate(conn)
    except DatabaseError as exc:
        conn.close()
        raise StartupError(str(exc)) from exc
    return conn


__all__ = ["Connection", "StartupError", "default_data_dir", "open_store"]
