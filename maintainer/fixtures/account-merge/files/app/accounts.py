"""User account, token, session, and audit-event operations."""


class AccountMergeError(Exception):
    """Raised when an account reassignment or merge request is invalid."""


def create_user(conn, email, display_name, tier="free", created_at="2026-01-01T00:00:00Z"):
    cur = conn.execute(
        "INSERT INTO users (email, display_name, tier, created_at) VALUES (?, ?, ?, ?)",
        (email, display_name, tier, created_at),
    )
    conn.commit()
    return cur.lastrowid


def get_user(conn, user_id):
    row = conn.execute(
        "SELECT id, email, display_name, tier, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        "id": row[0],
        "email": row[1],
        "display_name": row[2],
        "tier": row[3],
        "created_at": row[4],
    }


def add_api_token(conn, token_hash, user_id, label, revoked=0):
    conn.execute(
        "INSERT INTO api_tokens (token_hash, user_id, label, revoked) VALUES (?, ?, ?, ?)",
        (token_hash, user_id, label, revoked),
    )
    conn.commit()


def add_session(conn, session_id, user_id, expires_at):
    conn.execute(
        "INSERT INTO sessions (session_id, user_id, expires_at) VALUES (?, ?, ?)",
        (session_id, user_id, expires_at),
    )
    conn.commit()


def record_audit_event(conn, user_id, action, created_at):
    cur = conn.execute(
        "INSERT INTO audit_events (user_id, action, created_at) VALUES (?, ?, ?)",
        (user_id, action, created_at),
    )
    conn.commit()
    return cur.lastrowid


def reassign_activity(conn, source_user_id, target_user_id):
    """Reassign activity records from source_user_id to target_user_id; returns per-table moved counts."""
    raise NotImplementedError


def merge_accounts(conn, source_user_id, target_user_id):
    """Consolidate source_user_id into target_user_id."""
    raise NotImplementedError
