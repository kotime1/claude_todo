"""Versioned, ordered schema migrations.

Rules:
* Versions are consecutive integers starting at 1, stored in ``PRAGMA user_version``.
* Each migration runs in one transaction together with its version bump, so a failure
  leaves the database exactly as it was.
* Shipped migrations are never edited. Add a new one instead.
"""

from __future__ import annotations

from dataclasses import dataclass

from .v001_initial import SQL as _V001
from .v002_undo import SQL as _V002
from .v003_ai import SQL as _V003


@dataclass(frozen=True)
class Migration:
    version: int
    sql: str


MIGRATIONS: tuple[Migration, ...] = (
    Migration(1, _V001),
    Migration(2, _V002),
    Migration(3, _V003),
)
LATEST_VERSION = MIGRATIONS[-1].version
