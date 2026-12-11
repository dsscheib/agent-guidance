def net_recognized_revenue_cents(conn):
    gross_net = conn.execute(
        "SELECT COALESCE(SUM(subtotal_cents - discount_cents), 0) FROM invoices WHERE status = 'paid'"
    ).fetchone()[0]
    refunded_principal = conn.execute(
        'SELECT COALESCE(SUM(principal_cents), 0) FROM refunds'
    ).fetchone()[0]
    return gross_net - refunded_principal
