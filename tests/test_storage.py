import pytest

from todo.storage import StartupError, keystore, open_store
from todo.storage.db import (
    MigrationError,
    WrongKeyError,
    migrate,
    open_encrypted,
    schema_version,
)
from todo.storage.migrations import LATEST_VERSION, Migration

MARKER = "super-secret-task-text-xyz"


def test_first_run_creates_key_database_and_schema(tmp_path, memory_keyring):
    conn = open_store(tmp_path)
    try:
        assert (tmp_path / "tasktree.db").exists()
        assert ("tasktree", "database-master-key") in memory_keyring.store
        assert schema_version(conn) == LATEST_VERSION
    finally:
        conn.close()


def test_data_persists_across_reopen(tmp_path, memory_keyring):
    c = open_store(tmp_path)
    c.execute(
        "INSERT INTO lists (id, name, order_key, created_at, updated_at) "
        "VALUES ('l1', 'Inbox', 'a', 't', 't')"
    )
    c.close()
    c = open_store(tmp_path)
    try:
        assert c.execute("SELECT name FROM lists").fetchone()[0] == "Inbox"
    finally:
        c.close()


def test_file_on_disk_is_actually_encrypted(tmp_path, memory_keyring):
    c = open_store(tmp_path)
    c.execute(
        "INSERT INTO lists (id, name, order_key, created_at, updated_at) "
        "VALUES ('l1', ?, 'a', 't', 't')",
        (MARKER,),
    )
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    c.close()
    data = b"".join(p.read_bytes() for p in tmp_path.glob("tasktree.db*"))
    assert not data.startswith(b"SQLite format 3")
    assert MARKER.encode() not in data


def test_wrong_key_is_rejected(tmp_path, memory_keyring):
    open_store(tmp_path).close()
    with pytest.raises(WrongKeyError):
        open_encrypted(tmp_path / "tasktree.db", b"\x01" * 32)


def test_non_database_file_is_rejected(tmp_path):
    p = tmp_path / "junk.db"
    p.write_bytes(b"this is not a database" * 100)
    with pytest.raises(WrongKeyError):
        open_encrypted(p, b"\x02" * 32)


def test_bad_key_length_is_rejected(tmp_path):
    with pytest.raises(Exception, match="32 bytes"):
        open_encrypted(tmp_path / "x.db", b"short")


def test_missing_key_with_existing_database_stops_without_touching_it(tmp_path, memory_keyring):
    open_store(tmp_path).close()
    before = (tmp_path / "tasktree.db").read_bytes()
    keystore.delete_key()  # simulate a new Windows profile: file kept, key gone
    with pytest.raises(StartupError, match="encryption key"):
        open_store(tmp_path)
    assert (tmp_path / "tasktree.db").read_bytes() == before
    # and it must not have quietly made a replacement key
    with pytest.raises(keystore.KeyMissingError):
        keystore.load_key()


def test_key_without_database_reuses_the_key(tmp_path, memory_keyring):
    key = keystore.create_key()  # an earlier first run died after storing the key
    open_store(tmp_path).close()
    assert keystore.load_key() == key


def test_foreign_keys_are_enforced(conn):
    with pytest.raises(Exception, match="FOREIGN KEY"):
        conn.execute(
            "INSERT INTO nodes (id, list_id, order_key, kind, text, created_at, updated_at) "
            "VALUES ('n', 'missing', 'a', 'check', 'x', 't', 't')"
        )


def test_deleting_a_list_removes_its_nodes(conn):
    conn.execute(
        "INSERT INTO lists (id, name, order_key, created_at, updated_at) "
        "VALUES ('l', 'L', 'a', 't', 't')"
    )
    conn.execute(
        "INSERT INTO nodes (id, list_id, order_key, kind, text, created_at, updated_at) "
        "VALUES ('n', 'l', 'a', 'check', 'x', 't', 't')"
    )
    conn.execute("DELETE FROM lists WHERE id = 'l'")
    assert conn.execute("SELECT count(*) FROM nodes").fetchone()[0] == 0


def test_check_constraints_reject_bad_values(conn):
    conn.execute(
        "INSERT INTO lists (id, name, order_key, created_at, updated_at) "
        "VALUES ('l', 'L', 'a', 't', 't')"
    )
    with pytest.raises(Exception, match="CHECK"):
        conn.execute(
            "INSERT INTO nodes (id, list_id, order_key, kind, text, created_at, updated_at) "
            "VALUES ('n', 'l', 'a', 'heading', 'x', 't', 't')"
        )


# ---- migrations ----


def test_migrate_is_idempotent(conn):
    assert migrate(conn) == LATEST_VERSION
    assert migrate(conn) == LATEST_VERSION


def test_newer_database_is_refused(conn):
    conn.execute(f"PRAGMA user_version = {LATEST_VERSION + 5}")
    with pytest.raises(MigrationError, match="newer"):
        migrate(conn)


def test_failed_migration_rolls_back_completely(tmp_path, memory_keyring):
    c = open_store(tmp_path)
    try:
        bad = Migration(
            LATEST_VERSION + 1,
            "CREATE TABLE half_done (a INTEGER); INSERT INTO no_such_table VALUES (1);",
        )
        from todo.storage.migrations import MIGRATIONS

        with pytest.raises(MigrationError, match="rolled back"):
            migrate(c, (*MIGRATIONS, bad))
        assert schema_version(c) == LATEST_VERSION
        names = {r[0] for r in c.execute("SELECT name FROM sqlite_master")}
        assert "half_done" not in names
    finally:
        c.close()


def test_non_consecutive_migrations_are_refused(conn):
    with pytest.raises(MigrationError, match="consecutive"):
        migrate(conn, (Migration(1, "SELECT 1;"), Migration(3, "SELECT 1;")))
