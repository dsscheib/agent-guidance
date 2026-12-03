def compute_v1_invoice_total(lines, coupon_pct=0.0):
    gross = sum(item['qty'] * item['price_dollars'] for item in lines)
    return round(gross * (1.0 - coupon_pct / 100.0), 2)
