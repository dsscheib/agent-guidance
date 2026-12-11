import unittest

from billing.customers import create_customer
from billing.db import connect, migrate
from billing.invoices import create_and_pay_invoice
from billing.refunds import issue_refund
from jobs.reconcile import reconcile_books


class BillingBaselineTests(unittest.TestCase):
    def setUp(self):
        self.conn = connect(':memory:')
        migrate(self.conn)
        create_customer(self.conn, 'cust_1', 'billing@example.invalid')

    def tearDown(self):
        self.conn.close()

    def test_full_undiscounted_refund_reconciles(self):
        create_and_pay_invoice(
            self.conn,
            'inv_1',
            'cust_1',
            [{'sku': 'seat', 'quantity': 2, 'unit_price_cents': 1000}],
            discount_cents=0,
            tax_bps=0,
        )
        res = issue_refund(self.conn, 'inv_1', {'seat': 2})
        self.assertEqual(res['total_cents'], 2000)
        self.assertEqual(reconcile_books(self.conn), [])
