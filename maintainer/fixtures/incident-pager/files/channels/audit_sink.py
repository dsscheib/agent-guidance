def enqueue_compliance_audit(conn, incident_id, due_at_utc):
    conn.execute(
        "INSERT INTO pending_dispatches (incident_id, channel_kind, target, due_at_utc, status) "
        "VALUES (?, 'compliance_audit', 'secops-archive', ?, 'pending')",
        (incident_id, due_at_utc),
    )
