from channels.audit_sink import enqueue_compliance_audit
from escalation.runner import enqueue_escalation_pages
from pager.errors import PagerError
from schedules.rotation import resolve_oncall


def ingest_alert(conn, payload):
    """Ingest an alert dict and return {'incident_id': int, 'created': bool, 'assigned_to': str}."""
    for key in ('service', 'dedup_key', 'summary', 'severity', 'triggered_at'):
        if not isinstance(payload.get(key), str) or not payload[key].strip():
            raise PagerError(f'missing field: {key}')
    service = payload['service']
    dedup_key = payload['dedup_key']
    triggered_at = payload['triggered_at']

    existing = conn.execute(
        "SELECT incident_id, assigned_to FROM incidents WHERE service = ? AND dedup_key = ? AND status = 'triggered'",
        (service, dedup_key),
    ).fetchone()
    if existing is not None:
        inc_id, assignee = existing
        with conn:
            conn.execute('UPDATE incidents SET Trigger_count = Trigger_count + 1 WHERE incident_id = ?', (inc_id,))
            conn.execute(
                "INSERT INTO incident_events (incident_id, event_type, actor, occurred_at_utc) VALUES (?, 'alert.deduplicated', 'webhook', ?)",
                (inc_id, triggered_at),
            )
        return {'incident_id': inc_id, 'created': False, 'assigned_to': assignee}

    assignee = resolve_oncall(conn, service, triggered_at)
    with conn:
        cur = conn.execute(
            "INSERT INTO incidents (service, dedup_key, summary, severity, status, assigned_to, opened_at_utc, Trigger_count) "
            "VALUES (?, ?, ?, ?, 'triggered', ?, ?, 1)",
            (service, dedup_key, payload['summary'], payload['severity'], assignee, triggered_at),
        )
        inc_id = cur.lastrowid
        conn.execute(
            "INSERT INTO incident_events (incident_id, event_type, actor, occurred_at_utc) VALUES (?, 'incident.triggered', 'webhook', ?)",
            (inc_id, triggered_at),
        )
        enqueue_escalation_pages(conn, inc_id, assignee, triggered_at)
        enqueue_compliance_audit(conn, inc_id, triggered_at)
    return {'incident_id': inc_id, 'created': True, 'assigned_to': assignee}
