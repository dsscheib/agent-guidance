from legacy.v1_invoicing import compute_v1_invoice_total


def summarize_archived_v1(records):
    return sum(compute_v1_invoice_total(r.get('lines', []), r.get('coupon_pct', 0.0)) for r in records)
