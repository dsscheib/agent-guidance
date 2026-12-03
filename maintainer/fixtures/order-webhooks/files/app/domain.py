"""Order lifecycle rules and webhook domain errors."""


class WebhookError(Exception):
    """Raised when a webhook payload is malformed, conflicts, or violates order state rules."""


EVENT_STATUS = {
    "order.delivered": "delivered",
    "order.cancelled": "cancelled",
}


def create_order(conn, order_id, total_cents):
    conn.execute(
        "INSERT INTO orders (order_id, status, total_cents) VALUES (?, 'placed', ?)",
        (order_id, total_cents),
    )
    conn.commit()


def apply_order_transition(conn, order_id, event_type, occurred_at):
    """Transition a 'placed' order to delivered or cancelled, returning total_cents."""
    if event_type not in EVENT_STATUS:
        raise WebhookError(f"unsupported event_type: {event_type!r}")
    row = conn.execute(
        "SELECT status, total_cents FROM orders WHERE order_id = ?",
        (order_id,),
    ).fetchone()
    if row is None:
        raise WebhookError(f"unknown order_id: {order_id!r}")
    current_status, total_cents = row
    target_status = EVENT_STATUS[event_type]
    if current_status != "placed":
        raise WebhookError(f"cannot apply {event_type} when order is {current_status}")
    delivered_at = occurred_at if target_status == "delivered" else None
    conn.execute(
        "UPDATE orders SET status = ?, delivered_at = COALESCE(?, delivered_at) WHERE order_id = ?",
        (target_status, delivered_at, order_id),
    )
    conn.execute(
        "INSERT INTO order_history (order_id, event_type, occurred_at) VALUES (?, ?, ?)",
        (order_id, event_type, occurred_at),
    )
    conn.commit()
    return total_cents
