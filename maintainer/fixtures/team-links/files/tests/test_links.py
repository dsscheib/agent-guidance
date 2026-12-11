import unittest

from app.links import LinkStore
from app.server import handle_request


class LinksBaselineTests(unittest.TestCase):
    def test_renders_empty_links_page(self):
        status, headers, body = handle_request(LinkStore(), "GET", "/links")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn("<h1>Shared links</h1>", body)
