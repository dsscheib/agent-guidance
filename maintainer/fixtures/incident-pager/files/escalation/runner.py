from pager.errors import PagerError


def enqueue_escalation_pages(conn, incident_id, assignee, opened_at_utc):
    conn.execute(
        "INSERT INTO pending_dispatches (incident_id, channel_kind, target, due_at_utc, status) "
        "VALUES (?, 'page', ?, ?, 'pending')",
        (incident_id, assignee, opened_at_utc),
    )
    conn.execute(
        "INSERT INTO pending_dispatches (incident_id, channel_kind, target, due_at_utc, status) "
        "VALUES (?, 'page', 'secondary-oncall', ?, 'pending')",
        (incident_id, opened_at_utc),
    )


def acknowledge_incident(conn, incident_id, actor, acked_at_utc='2026-11-02T04:10:00Z'):
    row = conn.execute('SELECT status FROM incidents WHERE incident_id = ?', (incident_id,)).fetchone()
    if row is None:
        raise PagerError(f'unknown incident: {incident_id}')
    if row[0] == 'resolved':
        raise PagerError('cannot acknowledge a resolved incident')
    with conn:
        conn.execute("UPDATE incidents SET status = 'acknowledged' WHERE incident_id = ?", (incident_id,))
        conn.execute(
            "INSERT INTO incident_events (incident_id, event_type, actor, occurred_at_utc) VALUES (?, 'incident.acknowledged', ?, ?)",
            (incident_id, actor, acked_at_utc),
        )
    return True
