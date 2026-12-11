CREATE TABLE oncall_shifts (
    shift_id INTEGER PRIMARY KEY AUTOINCREMENT,
    service TEXT NOT NULL,
    engineer TEXT NOT NULL,
    start_utc TEXT NOT NULL,
    end_utc TEXT NOT NULL
);

CREATE TABLE incidents (
    incident_id INTEGER PRIMARY KEY AUTOINCREMENT,
    service TEXT NOT NULL,
    dedup_key TEXT NOT NULL,
    summary TEXT NOT NULL,
    severity TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('triggered', 'acknowledged', 'resolved')),
    assigned_to TEXT NOT NULL,
    opened_at_utc TEXT NOT NULL,
    Trigger_count INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE incident_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id INTEGER NOT NULL REFERENCES incidents(incident_id),
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    occurred_at_utc TEXT NOT NULL
);

CREATE TABLE pending_dispatches (
    dispatch_id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id INTEGER NOT NULL REFERENCES incidents(incident_id),
    channel_kind TEXT NOT NULL CHECK (channel_kind IN ('page', 'compliance_audit')),
    target TEXT NOT NULL,
    due_at_utc TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'cancelled'))
);
