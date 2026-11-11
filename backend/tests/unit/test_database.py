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


def test_real_migrations_create_only_phase_two_tables(tmp_path):
    db_path = tmp_path / "proofpay.db"
    init_db(db_path)
    tables = _tables(db_path) - {"sqlite_sequence"}
    assert tables == {
        "schema_migrations",
        "projects",
        "messages",
        "agreement_drafts",
        "agreement_milestones",
        "ai_proposals",
        "draft_field_provenance",
    }
    # No approval, frozen-version, invoice, decision or memory tables before their phase.
    for later in ("approvals", "agreement_versions", "invoices", "decision_log", "memories"):
        assert later not in tables


def test_migration_0002_upgrades_a_0001_database_without_losing_data(tmp_path):
    from app.db.connection import MIGRATIONS_DIR

    only_0001 = tmp_path / "m"
    only_0001.mkdir()
    (only_0001 / "0001_workspace_and_drafts.sql").write_text(
        (MIGRATIONS_DIR / "0001_workspace_and_drafts.sql").read_text(encoding="utf-8"), encoding="utf-8"
    )
    db_path = tmp_path / "old.db"
    init_db(db_path, only_0001)
    with get_connection(db_path) as conn:
        conn.execute("INSERT INTO projects VALUES ('p', 'T', '', 'F', 'C', 't', 't')")
        conn.execute("INSERT INTO agreement_drafts (project_id, total_amount, created_at, updated_at) VALUES ('p', '500.00', 't', 't')")

    assert init_db(db_path) == ["0002_revisions_provenance.sql"]
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT total_amount, revision FROM agreement_drafts WHERE project_id = 'p'").fetchone()
    assert (row["total_amount"], row["revision"]) == ("500.00", 1)


@pytest.mark.parametrize("bad", ["", "abc", "1,000", "1.2.3", ".5", "5.", "-1", "1e3", "٥٠٠"])
def test_database_rejects_malformed_money_text(tmp_path, bad):
    db_path = tmp_path / "proofpay.db"
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute("INSERT INTO projects VALUES ('p', 'T', '', 'F', 'C', 't', 't')")
        conn.execute("INSERT INTO agreement_drafts (project_id, created_at, updated_at) VALUES ('p', 't', 't')")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO agreement_milestones VALUES ('m', 'p', 0, 'n', '', ?, 't', 't')", (bad,)
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE agreement_drafts SET total_amount = ? WHERE project_id = 'p'", (bad,))
        conn.execute("UPDATE agreement_drafts SET total_amount = '250.50' WHERE project_id = 'p'")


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
