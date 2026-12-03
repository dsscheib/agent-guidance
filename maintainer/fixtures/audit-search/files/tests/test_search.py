import unittest

from app.db import connect, migrate
from app.search import append_audit_event, search_audit_log


class AuditSearchBaselineTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")
        migrate(self.conn)
        append_audit_event(self.conn, "ada", "user.login", "2026-11-01T10:00:00Z")
        append_audit_event(self.conn, "ada", "user.logout", "2026-11-01T10:05:00Z")

    def tearDown(self):
        self.conn.close()

    def test_lists_recent_events(self):
        page = search_audit_log(self.conn, limit=10)
        self.assertEqual([x["action"] for x in page["items"]], ["user.logout", "user.login"])
        self.assertFalse(page["has_more"])
