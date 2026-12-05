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


class FakeJSONResponse:
    status_code = 200
    headers = {"content-type": "text/html"}

    def __init__(self, payload=None, url=""):
        self._payload = payload
        self.url = url

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class FakeOpenAISession:
    def post(self, url, **kwargs):
        result = {
            "url": "https://budget.us.abgcustomerservice.com/login",
            "page_title": "Budget Customer Service",
            "reason": "Official Budget customer-service case portal.",
            "is_online_filing_portal": True,
        }
        return FakeJSONResponse({"output_text": __import__("json").dumps(result)})

    def get(self, url, **kwargs):
        return FakeJSONResponse(url=url)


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

    @patch.dict("os.environ", {"OPENAI_API_KEY": ""})
    @patch("company_complaint_portal._public_host", return_value=True)
    def test_local_crawler_remains_fallback_without_api_key(self, _):
        result = portal.discover_complaint_portal("example.com", "Example", FakeSession())
        self.assertEqual(result["method"], "local_crawler")

    @patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"})
    @patch.dict("company_complaint_portal._VERIFIED_PORTALS", {}, clear=True)
    @patch("company_complaint_portal._public_host", return_value=True)
    def test_openai_can_select_verified_official_service_domain(self, _):
        result = portal.discover_complaint_portal(
            "https://www.budget.com", "Budget", FakeOpenAISession()
        )
        self.assertEqual(
            result["url"], "https://budget.us.abgcustomerservice.com/login"
        )
        self.assertEqual(result["method"], "openai_web_search")

    @patch("company_complaint_portal._public_host", return_value=True)
    def test_budget_uses_verified_case_portal_not_phone_directory(self, _):
        result = portal.discover_complaint_portal(
            "https://www.budget.com", "Budget", FakeSession()
        )
        self.assertEqual(
            result["url"], "https://budget.us.abgcustomerservice.com/login"
        )
        self.assertEqual(result["method"], "verified_portal_registry")


if __name__ == "__main__":
    unittest.main()

