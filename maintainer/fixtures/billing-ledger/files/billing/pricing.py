from billing.errors import BillingError


def allocate_proportionally(total_to_split, weights):
    if total_to_split < 0:
        raise BillingError('negative allocation')
    weight_sum = sum(weights)
    if total_to_split == 0 or weight_sum == 0:
        return [0 for _ in weights]
    shares = []
    rem_items = []
    allocated = 0
    for idx, w in enumerate(weights):
        num = total_to_split * w
        base = num // weight_sum
        shares.append(base)
        allocated += base
        rem_items.append((num % weight_sum, idx))
    rem_items.sort(key=lambda pair: (-pair[0], pair[1]))
    for _, idx in rem_items[: total_to_split - allocated]:
        shares[idx] += 1
    return shares


def compute_tax_cents(net_cents, tax_bps):
    return (net_cents * tax_bps + 5000) // 10000
