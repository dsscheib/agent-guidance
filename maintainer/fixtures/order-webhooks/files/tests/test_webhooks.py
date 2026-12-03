import json
import unittest

from app.db import connect, migrate
from app.domain import create_order
from app.webhooks import process_webhook


class WebhookBaselineTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")
        migrate(self.conn)
        create_order(self.conn, "ord_1", 2500)

    def tearDown(self):
        self.conn.close()

    def test_delivers_placed_order(self):
        applied = process_webhook(
            self.conn,
            json.dumps({
                "event_id": "evt_1",
                "event_type": "order.delivered",
                "order_id": "ord_1",
                "occurred_at": "2026-11-20T12:00:00Z",
            }),
        )
        self.assertTrue(applied)
        status, delivered_at = self.conn.execute(
            "SELECT status, delivered_at FROM orders WHERE order_id = 'ord_1'"
        ).fetchone()
        self.assertEqual(status, "delivered")
        self.assertEqual(delivered_at, "2026-11-20T12:00:00Z")
