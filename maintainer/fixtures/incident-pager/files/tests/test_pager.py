import json
import unittest

from pager.cli import run_cli
from pager.db import connect, migrate
from pager.ingest import ingest_alert
from schedules.rotation import add_shift


class PagerBaselineTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(':memory:')
        migrate(self.conn)
        add_shift(self.conn, 'payments', 'alice', '2026-11-02T00:00:00Z', '2026-11-02T04:00:00Z')
        add_shift(self.conn, 'payments', 'bob', '2026-11-02T04:00:00Z', '2026-11-02T08:00:00Z')

    def tearDown(self):
        self.conn.close()

    def test_ingests_and_lists_utc_incident(self):
        res = ingest_alert(self.conn, {
            'service': 'payments',
            'dedup_key': 'db-conn-pool',
            'summary': 'Pool exhausted',
            'severity': 'high',
            'triggered_at': '2026-11-02T01:00:00Z',
        })
        self.assertTrue(res['created'])
        self.assertEqual(res['assigned_to'], 'alice')
        listed = json.loads(run_cli(self.conn, ['list-incidents']))
        self.assertEqual(len(listed), 1)
