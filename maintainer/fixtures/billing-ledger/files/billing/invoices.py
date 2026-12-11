from billing.errors import BillingError
from billing.pricing import allocate_proportionally, compute_tax_cents
from ledger.accounts import CASH, REVENUE, TAX_PAYABLE
from ledger.journal import post_entry_group


def create_and_pay_invoice(conn, invoice_id, customer_id, items, *, discount_cents=0, tax_bps=0, issued_at='2026-11-01T00:00:00Z'):
    if not items:
        raise BillingError('invoice requires at least one line item')
    gross_list = [it['quantity'] * it['unit_price_cents'] for it in items]
    subtotal = sum(gross_list)
    if discount_cents < 0 or discount_cents > subtotal:
        raise BillingError('invalid discount_cents')
    disc_shares = allocate_proportionally(discount_cents, gross_list)
    net_list = [g - d for g, d in zip(gross_list, disc_shares)]
    net_subtotal = sum(net_list)
    invoice_tax = compute_tax_cents(net_subtotal, tax_bps)
    tax_shares = allocate_proportionally(invoice_tax, net_list)
    total_cents = net_subtotal + invoice_tax
    with conn:
        conn.execute(
            'INSERT INTO invoices (invoice_id, customer_id, status, subtotal_cents, discount_cents, '
            'tax_bps, tax_cents, total_cents, refunded_cents, issued_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)',
            (invoice_id, customer_id, 'paid', subtotal, discount_cents, tax_bps, invoice_tax, total_cents, issued_at),
        )
        for it, gross, d_share, net, t_share in zip(items, gross_list, disc_shares, net_list, tax_shares):
            conn.execute(
                'INSERT INTO invoice_lines (invoice_id, sku, quantity, unit_price_cents, gross_cents, '
                'discount_share_cents, net_cents, tax_cents, refunded_qty) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)',
                (invoice_id, it['sku'], it['quantity'], it['unit_price_cents'], gross, d_share, net, t_share),
            )
        entries = [
            {'account': CASH, 'debit_cents': total_cents, 'memo': f'invoice {invoice_id}'},
            {'account': REVENUE, 'credit_cents': net_subtotal, 'memo': f'invoice {invoice_id}'},
        ]
        if invoice_tax > 0:
            entries.append({'account': TAX_PAYABLE, 'credit_cents': invoice_tax, 'memo': f'invoice {invoice_id}'})
        post_entry_group(conn, f'inv:{invoice_id}', entries)
    return {'invoice_id': invoice_id, 'total_cents': total_cents, 'tax_cents': invoice_tax}
