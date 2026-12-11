def issue_partial_refund_v1(v1_record, qty_to_refund):
    """Frozen v1 archive helper — do not use for v2 SQLite invoices."""
    unit = v1_record['total_dollars'] / max(v1_record['qty'], 1)
    return round(unit * qty_to_refund, 2)
