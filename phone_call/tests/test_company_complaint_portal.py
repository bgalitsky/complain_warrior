import unittest
from unittest.mock import patch

import company_complaint_portal as portal


class FakeResponse:
    def __init__(self, url, html):
        self.url = url
        self._html = html.encode()
        self.encoding = "utf-8"
        self.headers = {"content-type": "text/html"}

    def raise_for_status(self):
        return None

    def iter_content(self, size):
        yield self._html


class FakeSession:
    def get(self, url, **kwargs):
        if url.rstrip("/") == "https://example.com":
            return FakeResponse(url, '<a href="/support">Support</a><a href="https://evil.test/form">Complaint</a>')
        if url.endswith("/support"):
            return FakeResponse(url, '<form action="/support/complaint"></form><a href="/support/complaint">File a complaint</a>')
        raise RuntimeError("not found")


class ComplaintPortalTests(unittest.TestCase):
    @patch("company_complaint_portal._public_host", return_value=True)
    def test_prefers_first_party_complaint_form(self, _):
        result = portal.discover_complaint_portal("example.com", FakeSession())
        self.assertEqual(result["url"], "https://example.com/support/complaint")
        self.assertGreaterEqual(result["score"], 100)

    def test_requires_valid_website(self):
        self.assertFalse(portal.discover_complaint_portal("")["url"])

    def test_rejects_cross_site_links(self):
        self.assertFalse(portal._same_company_host("https://evil.test/form", "https://example.com"))


if __name__ == "__main__":
    unittest.main()
