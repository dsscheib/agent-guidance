"""Audit log persistence and cursor-paginated search."""
from app.cursor import decode_cursor, encode_cursor


class InvalidSearchError(ValueError):
    """Raised when search parameters or pagination cursors are invalid."""


def append_audit_event(conn, actor, action, created_at):
    cur = conn.execute(
        "INSERT INTO audit_log (actor, action, created_at) VALUES (?, ?, ?)",
        (actor, action, created_at),
    )
    conn.commit()
    return cur.lastrowid


def search_audit_log(conn, *, actor=None, action_prefix=None, limit=20, cursor=None, sort_order="desc"):
    """Search audit_log entries and return {"items", "next_cursor", "has_more"}."""
    if not isinstance(limit, int) or limit < 1 or limit > 100:
        raise InvalidSearchError(f"invalid limit: {limit!r}")
    clauses = []
    params = []
    if actor is not None:
        clauses.append("actor = ?")
        params.append(actor)
    if action_prefix is not None:
        clauses.append("action LIKE ?")
        params.append(f"{action_prefix}%")
    if cursor is not None:
        cursor_ts = decode_cursor(cursor)
        op = "<" if sort_order == "desc" else ">"
        clauses.append(f"created_at {op} ?")
        params.append(cursor_ts)
    where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = (
        "SELECT id, actor, action, created_at FROM audit_log"
        f"{where_sql} ORDER BY created_at {sort_order} LIMIT ?"
    )
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    items = [
        {"id": r[0], "actor": r[1], "action": r[2], "created_at": r[3]}
        for r in rows
    ]
    has_more = len(items) == limit
    next_cursor = encode_cursor(items[-1]["created_at"]) if has_more and items else None
    return {"items": items, "next_cursor": next_cursor, "has_more": has_more}
