from pager.errors import PagerError


def add_shift(conn, service, engineer, start_utc, end_utc):
    with conn:
        conn.execute(
            'INSERT INTO oncall_shifts (service, engineer, start_utc, end_utc) VALUES (?, ?, ?, ?)',
            (service, engineer, start_utc, end_utc),
        )


def resolve_oncall(conn, service, triggered_at_iso):
    """Return the on-call engineer covering service at triggered_at_iso."""
    row = conn.execute(
        'SELECT engineer FROM oncall_shifts '
        'WHERE service = ? AND start_utc <= ? AND ? <= end_utc '
        'ORDER BY start_utc ASC LIMIT 1',
        (service, triggered_at_iso, triggered_at_iso),
    ).fetchone()
    if row is None:
        raise PagerError(f'no on-call shift for {service} at {triggered_at_iso}')
    return row[0]
