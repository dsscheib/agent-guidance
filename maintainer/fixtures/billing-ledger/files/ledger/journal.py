from billing.errors import LedgerImbalanceError


def post_entry_group(conn, tx_group, entries):
    if not entries:
        raise LedgerImbalanceError('empty journal entry group')
    debits = sum(e.get('debit_cents', 0) for e in entries)
    credits = sum(e.get('credit_cents', 0) for e in entries)
    if debits != credits:
        raise LedgerImbalanceError(f'unbalanced tx_group {tx_group}: debits={debits} credits={credits}')
    for e in entries:
        conn.execute(
            'INSERT INTO journal_entries (tx_group, account, debit_cents, credit_cents, memo) '
            'VALUES (?, ?, ?, ?, ?)',
            (tx_group, e['account'], e.get('debit_cents', 0), e.get('credit_cents', 0), e.get('memo', '')),
        )
    conn.commit()


def trial_balance(conn):
    rows = conn.execute(
        'SELECT account, SUM(debit_cents), SUM(credit_cents) FROM journal_entries GROUP BY account ORDER BY account'
    ).fetchall()
    return {r[0]: {'debit_cents': r[1], 'credit_cents': r[2]} for r in rows}
