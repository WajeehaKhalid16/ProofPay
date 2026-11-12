"""Memory persistence, review, supersession, history and search.

Memories are conversation context. Nothing here touches agreement drafts,
versions or approvals, and no other module reads memories to make decisions
about agreements or payments.
"""

import sqlite3

from app.api.schemas.memory import (
    MemoryEventOut,
    MemoryHistory,
    MemoryOut,
    MemorySourceOut,
    ScoredMemory,
)
from app.db import read_snapshot, transaction
from app.db.helpers import now_iso
from app.errors import InvalidInputError, NotFoundError
from app.identity.service import Actor
from app.retrieval.keyword import rank

_SOURCES_SQL = """
SELECT s.memory_id, s.message_id, s.excerpt, s.stated_by_role, p.display_name AS stated_by_name
FROM memory_sources s
JOIN messages m ON m.id = s.message_id
LEFT JOIN participants p ON p.id = m.participant_id
WHERE s.memory_id IN ({ids})
ORDER BY s.message_id
"""


def _outs(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[MemoryOut]:
    if not rows:
        return []
    ids = [r["id"] for r in rows]
    sources: dict[str, list[MemorySourceOut]] = {i: [] for i in ids}
    for s in conn.execute(_SOURCES_SQL.format(ids=",".join("?" * len(ids))), ids):
        sources[s["memory_id"]].append(
            MemorySourceOut(
                message_id=s["message_id"],
                excerpt=s["excerpt"],
                stated_by_role=s["stated_by_role"],
                stated_by_name=s["stated_by_name"],
            )
        )
    return [
        MemoryOut(
            id=r["id"],
            category=r["category"],
            statement=r["statement"],
            basis=r["basis"],
            status=r["status"],
            sources=sources[r["id"]],
            supersedes_id=r["supersedes_id"],
            superseded_by_id=r["superseded_by_id"],
            duplicate_of_id=r["duplicate_of_id"],
            extraction_id=r["extraction_id"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )
        for r in rows
    ]


def list_memories(
    conn: sqlite3.Connection, project_id: str, *, statuses: list[str] | None = None, category: str | None = None
) -> list[MemoryOut]:
    sql = "SELECT * FROM memories WHERE project_id = ?"
    params: list = [project_id]
    if statuses:
        sql += f" AND status IN ({','.join('?' * len(statuses))})"
        params += statuses
    if category:
        sql += " AND category = ?"
        params.append(category)
    with read_snapshot(conn):
        # rowid breaks ties between memories created in the same transaction
        # (same timestamp), so the order is always insertion order.
        rows = conn.execute(sql + " ORDER BY created_at, rowid", params).fetchall()
        return _outs(conn, rows)


def get_memory(conn: sqlite3.Connection, project_id: str, memory_id: str) -> MemoryOut:
    row = conn.execute("SELECT * FROM memories WHERE id = ? AND project_id = ?", (memory_id, project_id)).fetchone()
    if row is None:
        raise NotFoundError("Memory not found.", code="MEMORY_NOT_FOUND")
    return _outs(conn, [row])[0]


def record_event(conn: sqlite3.Connection, memory_id: str, event: str, actor_id: str | None, detail: str = "") -> None:
    conn.execute(
        "INSERT INTO memory_events (memory_id, event, actor_id, detail, created_at) VALUES (?, ?, ?, ?, ?)",
        (memory_id, event, actor_id, detail, now_iso()),
    )


def review(conn: sqlite3.Connection, project_id: str, actor: Actor, accept: list[str], reject: list[str]) -> list[MemoryOut]:
    """Accept or reject candidates. Accepting re-checks duplicates and applies supersession."""
    if set(accept) & set(reject):
        raise InvalidInputError("A memory cannot be both accepted and rejected.")
    with transaction(conn):
        rows = {
            r["id"]: r
            for r in conn.execute(
                f"SELECT * FROM memories WHERE project_id = ? AND id IN ({','.join('?' * len(accept + reject)) or 'NULL'})",
                [project_id, *accept, *reject],
            )
        }
        unknown = [i for i in accept + reject if i not in rows]
        if unknown:
            raise NotFoundError("Some memories were not found in this project.", code="MEMORY_NOT_FOUND")
        not_candidates = [i for i in accept + reject if rows[i]["status"] != "candidate"]
        if not_candidates:
            raise InvalidInputError("Only candidate memories can be reviewed.", code="MEMORY_NOT_CANDIDATE")
        ts = now_iso()
        for mid in reject:
            conn.execute("UPDATE memories SET status = 'rejected', reviewed_by = ?, updated_at = ? WHERE id = ?", (actor.participant_id, ts, mid))
            record_event(conn, mid, "rejected", actor.participant_id)
        for mid in accept:
            row = rows[mid]
            dup = conn.execute(
                "SELECT id FROM memories WHERE project_id = ? AND normalized_key = ? AND status = 'active' AND id != ?",
                (project_id, row["normalized_key"], mid),
            ).fetchone()
            if dup:
                conn.execute(
                    "UPDATE memories SET status = 'duplicate', duplicate_of_id = ?, reviewed_by = ?, updated_at = ? WHERE id = ?",
                    (dup["id"], actor.participant_id, ts, mid),
                )
                record_event(conn, mid, "duplicate", actor.participant_id, f"Same as {dup['id']}")
                continue
            conn.execute("UPDATE memories SET status = 'active', reviewed_by = ?, updated_at = ? WHERE id = ?", (actor.participant_id, ts, mid))
            record_event(conn, mid, "accepted", actor.participant_id)
            old = row["supersedes_id"]
            if old:
                target = conn.execute("SELECT status FROM memories WHERE id = ? AND project_id = ?", (old, project_id)).fetchone()
                if target and target["status"] == "active":
                    conn.execute(
                        "UPDATE memories SET status = 'superseded', superseded_by_id = ?, updated_at = ? WHERE id = ?",
                        (mid, ts, old),
                    )
                    record_event(conn, old, "superseded", actor.participant_id, f"Replaced by {mid}")
    return list_memories(conn, project_id, statuses=None)


def history(conn: sqlite3.Connection, project_id: str, memory_id: str) -> MemoryHistory:
    with read_snapshot(conn):
        memory = get_memory(conn, project_id, memory_id)
        # Walk back to the oldest memory, then forward to the newest.
        start = memory_id
        seen = {start}
        while True:
            row = conn.execute("SELECT supersedes_id FROM memories WHERE id = ? AND project_id = ?", (start, project_id)).fetchone()
            prev = row["supersedes_id"] if row else None
            if not prev or prev in seen:
                break
            seen.add(prev)
            start = prev
        chain_ids, current = [], start
        while current and current not in chain_ids:
            chain_ids.append(current)
            nxt = conn.execute("SELECT superseded_by_id FROM memories WHERE id = ? AND project_id = ?", (current, project_id)).fetchone()
            current = nxt["superseded_by_id"] if nxt else None
        rows = [conn.execute("SELECT * FROM memories WHERE id = ?", (i,)).fetchone() for i in chain_ids]
        chain = _outs(conn, [r for r in rows if r is not None])
        events = conn.execute(
            f"""SELECT e.memory_id, e.event, e.detail, e.created_at, p.display_name AS actor_name
                FROM memory_events e LEFT JOIN participants p ON p.id = e.actor_id
                WHERE e.memory_id IN ({','.join('?' * len(chain_ids))}) ORDER BY e.id""",
            chain_ids,
        ).fetchall()
    return MemoryHistory(
        memory=memory,
        chain=chain,
        events=[MemoryEventOut(**dict(e)) for e in events],
    )


def search(conn: sqlite3.Connection, project_id: str, query: str, limit: int = 8) -> list[ScoredMemory]:
    """Active memories of this project ranked by keyword relevance."""
    memories = list_memories(conn, project_id, statuses=["active"])
    ranked = rank(query, memories, lambda m: m.statement + " " + " ".join(s.excerpt for s in m.sources), limit)
    return [ScoredMemory(memory=m, score=s) for m, s in ranked]
