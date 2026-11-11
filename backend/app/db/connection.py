"""SQLite connection handling and database initialization.

- Connections run in autocommit mode; writes that must be atomic go through
  ``transaction()``, which issues an explicit BEGIN / COMMIT / ROLLBACK.
- ``init_db()`` creates the database directory and file if needed and applies
  any pending SQL migrations from ``app/db/migrations`` in filename order.

No domain tables (agreements, invoices, memory, decisions) are created in
Phase 1. Those arrive later as migration files.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

_MIGRATIONS_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    name       TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
)
"""


def connect(db_path: Path) -> sqlite3.Connection:
    """Open a connection with safe defaults."""
    # check_same_thread=False: FastAPI may open a request's connection in one
    # worker thread and use it in another. Each connection still belongs to
    # exactly one request and is never shared between requests.
    conn = sqlite3.connect(db_path, isolation_level=None, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def get_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a connection and always close it."""
    conn = connect(db_path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run a block atomically: commit on success, roll back on any error."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


@contextmanager
def read_snapshot(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run several SELECTs against one consistent snapshot.

    Inside an existing transaction this is a no-op (that transaction already
    gives a consistent view).
    """
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN")
    try:
        yield conn
    finally:
        conn.execute("COMMIT")


def _apply_migration(conn: sqlite3.Connection, path: Path) -> None:
    sql = path.read_text(encoding="utf-8")
    try:
        # executescript runs the whole file; the explicit BEGIN keeps the
        # migration and its bookkeeping row in a single transaction.
        conn.executescript("BEGIN IMMEDIATE;\n" + sql)
        conn.execute("INSERT INTO schema_migrations (name) VALUES (?)", (path.name,))
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def init_db(db_path: Path, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    """Create the database if needed and apply pending migrations.

    Safe to call repeatedly. Returns the names of migrations applied by this
    call (empty when the database is already up to date).
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    applied: list[str] = []
    with get_connection(db_path) as conn:
        conn.execute(_MIGRATIONS_TABLE)
        done = {row["name"] for row in conn.execute("SELECT name FROM schema_migrations")}
        for path in sorted(migrations_dir.glob("*.sql")):
            if path.name not in done:
                _apply_migration(conn, path)
                applied.append(path.name)
    return applied
