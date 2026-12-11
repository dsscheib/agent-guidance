import unittest

from app.accounts import add_api_token, add_session, create_user, get_user, record_audit_event
from app.db import connect, migrate


class AccountBaselineTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")
        migrate(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_creates_user_and_activity(self):
        uid = create_user(self.conn, "ada@example.invalid", "Ada", tier="pro")
        add_api_token(self.conn, "tok_1", uid, "cli")
        add_session(self.conn, "sess_1", uid, "2026-12-31T00:00:00Z")
        record_audit_event(self.conn, uid, "login", "2026-11-01T09:00:00Z")
        self.assertEqual(get_user(self.conn, uid)["tier"], "pro")
