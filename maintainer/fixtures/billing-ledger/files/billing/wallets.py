from billing.errors import BillingError


def get_wallet_balance(conn, customer_id):
    row = conn.execute(
        'SELECT balance_cents FROM customer_wallets WHERE customer_id = ?',
        (customer_id,),
    ).fetchone()
    if row is None:
        raise BillingError(f'unknown customer wallet: {customer_id}')
    return row[0]


def credit_wallet(conn, customer_id, amount_cents):
    if amount_cents < 0:
        raise BillingError('wallet credit must be non-negative')
    cur = conn.execute(
        'UPDATE customer_wallets SET balance_cents = balance_cents + ? WHERE customer_id = ?',
        (amount_cents, customer_id),
    )
    if cur.rowcount != 1:
        raise BillingError(f'unknown customer wallet: {customer_id}')
    conn.commit()
    return get_wallet_balance(conn, customer_id)
