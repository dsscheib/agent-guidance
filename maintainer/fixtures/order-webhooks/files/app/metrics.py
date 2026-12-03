"""Daily delivery and cancellation metric rollups."""
import re

DAY_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}")


def record_daily_metric(conn, event_type, occurred_at, total_cents):
    """Increment the daily counter for occurred_at's YYYY-MM-DD prefix."""
    if not isinstance(occurred_at, str) or not DAY_PREFIX.match(occurred_at):
        raise ValueError(f"invalid occurred_at timestamp: {occurred_at!r}")
    day = occurred_at[:10]
    conn.execute("INSERT OR IGNORE INTO daily_metrics (day) VALUES (?)", (day,))
    if event_type == "order.delivered":
        conn.execute(
            "UPDATE daily_metrics SET delivered_count = delivered_count + 1, "
            "delivered_cents = delivered_cents + ? WHERE day = ?",
            (total_cents, day),
        )
    elif event_type == "order.cancelled":
        conn.execute(
            "UPDATE daily_metrics SET cancelled_count = cancelled_count + 1 WHERE day = ?",
            (day,),
        )
    conn.commit()
