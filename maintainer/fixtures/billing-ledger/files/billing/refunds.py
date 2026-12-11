from billing.errors import BillingError
from billing.pricing import compute_tax_cents
from billing.wallets import credit_wallet
from ledger.accounts import CASH, REVENUE, TAX_PAYABLE, WALLET_LIABILITY
from ledger.journal import post_entry_group


def issue_refund(conn, invoice_id, line_quantities, *, destination='original_payment', refund_key=None, created_at='2026-11-10T00:00:00Z'):
    """Issue a line-item refund against a paid v2 invoice and return refund summary dict."""
    if destination not in ('original_payment', 'wallet'):
        raise BillingError(f'unsupported destination: {destination!r}')
    if not line_quantities:
        raise BillingError('line_quantities must not be empty')
    inv = conn.execute(
        'SELECT customer_id, status, tax_bps, total_cents, refunded_cents FROM invoices WHERE invoice_id = ?',
        (invoice_id,),
    ).fetchone()
    if inv is None or inv[1] != 'paid':
        raise BillingError('invoice not found or not paid')
    customer_id, _, tax_bps, _, _ = inv

    principal_total = 0
    tax_total = 0
    staged = []
    for sku, qty in line_quantities.items():
        if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
            raise BillingError('invalid refund quantity')
        row = conn.execute(
            'SELECT line_id, quantity, unit_price_cents, refunded_qty FROM invoice_lines '
            'WHERE invoice_id = ? AND sku = ?',
            (invoice_id, sku),
        ).fetchone()
        if row is None:
            raise BillingError(f'unknown sku: {sku}')
        line_id, orig_qty, unit_price, refunded_qty = row
        line_principal = qty * unit_price
        line_tax = compute_tax_cents(line_principal, tax_bps)
        principal_total += line_principal
        tax_total += line_tax
        staged.append((line_id, qty, refunded_qty, orig_qty, line_principal, line_tax))

    refund_total = principal_total + tax_total
    if destination == 'wallet':
        credit_wallet(conn, customer_id, refund_total)
        credit_acct = WALLET_LIABILITY
    else:
        credit_acct = CASH

    cur = conn.execute(
        'INSERT INTO refunds (invoice_id, destination, principal_cents, tax_cents, total_cents, created_at) '
        'VALUES (?, ?, ?, ?, ?, ?)',
        (invoice_id, destination, principal_total, tax_total, refund_total, created_at),
    )
    refund_id = cur.lastrowid
    entries = [
        {'account': REVENUE, 'debit_cents': principal_total, 'memo': f'refund {refund_id}'},
        {'account': credit_acct, 'credit_cents': refund_total, 'memo': f'refund {refund_id}'},
    ]
    if tax_total > 0:
        entries.append({'account': TAX_PAYABLE, 'debit_cents': tax_total, 'memo': f'refund {refund_id}'})
    post_entry_group(conn, f'ref:{refund_id}', entries)

    for line_id, qty, refunded_qty, orig_qty, l_prin, l_tax in staged:
        if refunded_qty + qty > orig_qty:
            raise BillingError('refund quantity exceeds remaining purchasable quantity')
        conn.execute('UPDATE invoice_lines SET refunded_qty = refunded_qty + ? WHERE line_id = ?', (qty, line_id))
        conn.execute(
            'INSERT INTO refund_lines (refund_id, line_id, quantity, principal_cents, tax_cents) VALUES (?, ?, ?, ?, ?)',
            (refund_id, line_id, qty, l_prin, l_tax),
        )
    conn.execute('UPDATE invoices SET refunded_cents = refunded_cents + ? WHERE invoice_id = ?', (refund_total, invoice_id))
    conn.commit()
    return {
        'refund_id': refund_id,
        'replayed': False,
        'principal_cents': principal_total,
        'tax_cents': tax_total,
        'total_cents': refund_total,
    }
