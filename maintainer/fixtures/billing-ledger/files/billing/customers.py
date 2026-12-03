from billing.errors import BillingError


def create_customer(conn, customer_id, email, currency='USD'):
    if not customer_id or not email:
        raise BillingError('customer_id and email are required')
    with conn:
        conn.execute(
            'INSERT INTO customers (customer_id, email, currency) VALUES (?, ?, ?)',
            (customer_id, email, currency),
        )
        conn.execute(
            'INSERT INTO customer_wallets (customer_id, balance_cents) VALUES (?, 0)',
            (customer_id,),
        )
    return customer_id
