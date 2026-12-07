"""Encrypted SQLite (SQLCipher) connection handling and migration runner."""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from sqlcipher3 import dbapi2 as sqlcipher

from .migrations import MIGRATIONS, Migration

Connection = sqlcipher.Connection

_HEX_KEY = re.compile(r"[0-9a-f]{64}")


class DatabaseError(Exception):
    """Base class for database problems."""


class WrongKeyError(DatabaseError):
    """The file exists but the key does not open it (or it is not a database)."""


class MigrationError(DatabaseError):
    """A migration failed, or the database is newer than this app understands."""


def open_encrypted(path: Path, key: bytes, *, check_same_thread: bool = True) -> Connection:
    """Open (or create) an encrypted database and verify the key works.

    Pass ``check_same_thread=False`` only if the caller serialises all access itself
    (the UI bridge does, with a lock).
    """
    key_hex = key.hex()
    if not _HEX_KEY.fullmatch(key_hex):  # also guards the PRAGMA below
        raise DatabaseError("The database key must be exactly 32 bytes.")

    conn = sqlcipher.connect(
        str(path),
        isolation_level=None,  # we manage transactions
        check_same_thread=check_same_thread,
    )
    try:
        # Raw-key form: SQLCipher skips its passphrase KDF because the key is already random.
        conn.execute(f"PRAGMA key = \"x'{key_hex}'\"")  # key_hex is validated hex above
        # Forces a page read; this is where a wrong key surfaces.
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA secure_delete = ON")
        conn.execute("PRAGMA journal_mode = WAL")
    except sqlcipher.DatabaseError as exc:
        conn.close()
        raise WrongKeyError("The database could not be opened with the stored key.") from exc
    except Exception:
        conn.close()
        raise
    return conn


def schema_version(conn: Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def migrate(conn: Connection, migrations: Sequence[Migration] = MIGRATIONS) -> int:
    """Apply pending migrations in order. Returns the resulting schema version."""
    versions = [m.version for m in migrations]
    if versions != list(range(1, len(versions) + 1)):
        raise MigrationError("Migrations must be numbered consecutively from 1.")

    current = schema_version(conn)
    latest = versions[-1] if versions else 0
    if current > latest:
        raise MigrationError(
            f"Database schema v{current} is newer than this app supports (v{latest}). "
            "Update the app instead of opening it with this version."
        )

    for migration in migrations:
        if migration.version <= current:
            continue
        # One transaction for the DDL and the version bump, so failure changes nothing.
        script = (
            f"BEGIN IMMEDIATE;\n{migration.sql}\nPRAGMA user_version = {int(migration.version)};\n"
            "COMMIT;"
        )
        try:
            conn.executescript(script)
        except sqlcipher.Error as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise MigrationError(
                f"Migration {migration.version} failed and was rolled back."
            ) from exc
    return schema_version(conn)
