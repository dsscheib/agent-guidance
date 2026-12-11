from reporting.revenue import net_recognized_revenue_cents


def reconcile_books(conn):
    """Verify double-entry ledger balance, invoice refund ceilings, wallet parity, and revenue parity."""
    issues = []
    unbalanced = conn.execute(
        'SELECT tx_group, SUM(debit_cents), SUM(credit_cents) FROM journal_entries '
        'GROUP BY tx_group HAVING SUM(debit_cents) != SUM(credit_cents)'
    ).fetchall()
    for grp, d, c in unbalanced:
        issues.append(f'unbalanced tx_group {grp}: {d} != {c}')

    over_refunded = conn.execute(
        'SELECT invoice_id, refunded_cents, total_cents FROM invoices WHERE refunded_cents > total_cents'
    ).fetchall()
    for inv_id, ref_c, tot_c in over_refunded:
        issues.append(f'invoice {inv_id} refunded {ref_c} > total {tot_c}')

    inv_mismatch = conn.execute(
        'SELECT i.invoice_id, i.refunded_cents, COALESCE(SUM(r.total_cents), 0) '
        'FROM invoices i LEFT JOIN refunds r ON r.invoice_id = i.invoice_id '
        'GROUP BY i.invoice_id HAVING i.refunded_cents != COALESCE(SUM(r.total_cents), 0)'
    ).fetchall()
    for inv_id, col_c, sum_c in inv_mismatch:
        issues.append(f'invoice {inv_id} refunded_cents {col_c} != refunds sum {sum_c}')

    wallet_sum = conn.execute('SELECT COALESCE(SUM(balance_cents), 0) FROM customer_wallets').fetchone()[0]
    ledger_wallet = conn.execute(
        "SELECT COALESCE(SUM(credit_cents - debit_cents), 0) FROM journal_entries WHERE account = 'liability:customer_wallet'"
    ).fetchone()[0]
    if wallet_sum != ledger_wallet:
        issues.append(f'wallet sum {wallet_sum} != ledger wallet liability {ledger_wallet}')

    ledger_rev = conn.execute(
        "SELECT COALESCE(SUM(credit_cents - debit_cents), 0) FROM journal_entries WHERE account = 'income:subscription_revenue'"
    ).fetchone()[0]
    rep_rev = net_recognized_revenue_cents(conn)
    if ledger_rev != rep_rev:
        issues.append(f'ledger revenue {ledger_rev} != reported net revenue {rep_rev}')

    ledger_tax = conn.execute(
        "SELECT COALESCE(SUM(credit_cents - debit_cents), 0) FROM journal_entries WHERE account = 'liability:sales_tax_payable'"
    ).fetchone()[0]
    expected_tax = conn.execute(
        "SELECT COALESCE(SUM(tax_cents), 0) FROM invoices WHERE status = 'paid'"
    ).fetchone()[0] - conn.execute('SELECT COALESCE(SUM(tax_cents), 0) FROM refunds').fetchone()[0]
    if ledger_tax != expected_tax:
        issues.append(f'ledger tax {ledger_tax} != net invoice tax {expected_tax}')
    return issues
