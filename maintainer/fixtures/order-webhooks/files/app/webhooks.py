"""Webhook ingestion entrypoint."""
import json

from app.domain import EVENT_STATUS, WebhookError, apply_order_transition
from app.metrics import DAY_PREFIX, record_daily_metric

REQUIRED_FIELDS = ("event_id", "event_type", "order_id", "occurred_at")


def parse_webhook(raw_body):
    try:
        payload = json.loads(raw_body)
    except (TypeError, ValueError) as exc:
        raise WebhookError("malformed JSON payload") from exc
    if not isinstance(payload, dict):
        raise WebhookError("webhook payload must be a JSON object")
    for key in REQUIRED_FIELDS:
        val = payload.get(key)
        if not isinstance(val, str) or not val.strip():
            raise WebhookError(f"missing or non-string field: {key}")
    if payload["event_type"] not in EVENT_STATUS:
        raise WebhookError(f"unsupported event_type: {payload['event_type']!r}")
    if not DAY_PREFIX.match(payload["occurred_at"]):
        raise WebhookError(f"invalid occurred_at: {payload['occurred_at']!r}")
    return payload


def process_webhook(conn, raw_body):
    """Ingest one webhook event JSON string; returns True if applied, False if duplicate."""
    payload = parse_webhook(raw_body)
    row = conn.execute(
        "SELECT total_cents FROM orders WHERE order_id = ?",
        (payload["order_id"],),
    ).fetchone()
    if row is None:
        raise WebhookError(f"unknown order_id: {payload['order_id']!r}")
    record_daily_metric(conn, payload["event_type"], payload["occurred_at"], row[0])
    apply_order_transition(conn, payload["order_id"], payload["event_type"], payload["occurred_at"])
    return True
