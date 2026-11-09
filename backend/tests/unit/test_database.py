import sqlite3

import pytest

from app.db import get_connection, init_db, transaction


def _tables(db_path):
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row["name"] for row in rows}


def test_init_creates_directory_and_file(tmp_path):
    db_path = tmp_path / "a" / "b" / "proofpay.db"
    init_db(db_path, migrations_dir=tmp_path / "no_migrations")
    assert db_path.exists()
    assert _tables(db_path) == {"schema_migrations"}


def test_init_with_real_migrations_dir_creates_no_domain_tables(tmp_path):
    db_path = tmp_path / "proofpay.db"
    init_db(db_path)
    assert _tables(db_path) == {"schema_migrations"}


def test_init_is_idempotent_and_applies_migrations_once(tmp_path):
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "0001_example.sql").write_text("CREATE TABLE example (id INTEGER PRIMARY KEY);")
    db_path = tmp_path / "proofpay.db"

    assert init_db(db_path, migrations) == ["0001_example.sql"]
    assert init_db(db_path, migrations) == []
    assert "example" in _tables(db_path)


def test_failed_migration_is_rolled_back(tmp_path):
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "0001_broken.sql").write_text(
        "CREATE TABLE half_done (id INTEGER PRIMARY KEY);\nTHIS IS NOT SQL;"
    )
    db_path = tmp_path / "proofpay.db"

    with pytest.raises(sqlite3.Error):
        init_db(db_path, migrations)

    assert "half_done" not in _tables(db_path)
    with get_connection(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 0


def test_transaction_commits_and_rolls_back(tmp_path):
    db_path = tmp_path / "proofpay.db"
    init_db(db_path, migrations_dir=tmp_path / "none")
    with get_connection(db_path) as conn:
        conn.execute("CREATE TABLE t (v INTEGER)")

        with transaction(conn):
            conn.execute("INSERT INTO t VALUES (1)")

        with pytest.raises(RuntimeError):
            with transaction(conn):
                conn.execute("INSERT INTO t VALUES (2)")
                raise RuntimeError("boom")

        assert [row["v"] for row in conn.execute("SELECT v FROM t")] == [1]


def test_foreign_keys_are_enforced(tmp_path):
    db_path = tmp_path / "proofpay.db"
    with get_connection(db_path) as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
