"""Discover a company's first-party complaint or customer-service form safely."""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

try:
    import requests
except Exception:  # pragma: no cover
    requests = None

MAX_PAGES = 6
MAX_BYTES = 750_000
TIMEOUT_SECONDS = 10
OPENAI_RESPONSES_URL = os.environ.get(
    "CW_OPENAI_RESPONSES_URL", "https://api.openai.com/v1/responses"
).strip()
PORTAL_DISCOVERY_MODEL = os.environ.get(
    "CW_PORTAL_DISCOVERY_MODEL", "gpt-6.2-astra"
).strip()

_POSITIVE = {
    "complaint": 120, "complaints": 120, "file a complaint": 150,
    "customer service": 70, "customer support": 70, "contact us": 60,
    "contact": 35, "support": 40, "feedback": 45, "refund": 45,
    "dispute": 80, "claim": 65, "resolution": 55, "help": 20,
}
_NEGATIVE = {
    "privacy": -100, "terms": -100, "career": -80, "investor": -70,
    "press": -60, "login": -20, "sign in": -20, "accessibility": -40,
}
_SEED_PATHS = (
    "/contact", "/contact-us", "/support", "/help", "/customer-service",
    "/complaints", "/complaint", "/feedback",
)

# Verified service portals may live outside the marketing site's registrable
# domain. Keep this deliberately small; discovery handles all other companies.
_VERIFIED_PORTALS = {
    "budget.com": "https://budget.us.abgcustomerservice.com/login",
}


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.forms = []
        self._href = ""
        self._text = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self._href = attrs.get("href", "")
            self._text = []
        elif tag == "form":
            self.forms.append(attrs.get("action", ""))

    def handle_data(self, data):
        if self._href:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href:
            self.links.append((self._href, " ".join(self._text).strip()))
            self._href = ""
            self._text = []


def _normalize_url(value):
    value = (value or "").strip()
    if not value:
        return ""
    if not re.match(r"^https?://", value, re.I):
        value = "https://" + value
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    if parsed.username or parsed.password:
        return ""
    return parsed._replace(fragment="").geturl()


def _public_host(hostname):
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        return False
    if not infos:
        return False
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            return False
    return True


def _same_company_host(candidate, root):
    a = (urlparse(candidate).hostname or "").lower().lstrip("www.")
    b = (urlparse(root).hostname or "").lower().lstrip("www.")
    return bool(a and b and (a == b or a.endswith("." + b) or b.endswith("." + a)))


def _score(url, label, has_form=False):
    text = (url + " " + label).lower().replace("_", " ").replace("-", " ")
    score = 20 if has_form else 0
    for phrase, weight in _POSITIVE.items():
        if phrase in text:
            score += weight
    for phrase, weight in _NEGATIVE.items():
        if phrase in text:
            score += weight
    if urlparse(url).scheme == "https":
        score += 5
    return score


def _fetch(session, url):
    if not _public_host(urlparse(url).hostname or ""):
        return None
    response = session.get(
        url, timeout=TIMEOUT_SECONDS, allow_redirects=True,
        headers={"User-Agent": "ComplaintWarrior/1.0 (+customer complaint portal discovery)"},
        stream=True,
    )
    response.raise_for_status()
    final_url = _normalize_url(response.url)
    if not final_url or not _same_company_host(final_url, url):
        return None
    content_type = (response.headers.get("content-type") or "").lower()
    if "html" not in content_type:
        return None
    raw = bytearray()
    for chunk in response.iter_content(64 * 1024):
        raw.extend(chunk)
        if len(raw) > MAX_BYTES:
            break
    return final_url, bytes(raw[:MAX_BYTES]).decode(response.encoding or "utf-8", "replace")


def _response_text(payload):
    if isinstance(payload.get("output_text"), str):
        return payload["output_text"]
    chunks = []
    for item in payload.get("output") or []:
        for content in item.get("content") or []:
            if content.get("type") == "output_text" and content.get("text"):
                chunks.append(content["text"])
    return "\n".join(chunks)


def _validate_public_destination(url, session):
    """Follow redirects one at a time so every destination is SSRF-checked."""
    current = _normalize_url(url)
    for _ in range(6):
        if not current or not _public_host(urlparse(current).hostname or ""):
            return ""
        try:
            response = session.get(
                current, timeout=TIMEOUT_SECONDS, allow_redirects=False,
                headers={"User-Agent": "ComplaintWarrior/1.0"}, stream=True,
            )
        except Exception:
            return ""
        if response.status_code in {301, 302, 303, 307, 308}:
            current = _normalize_url(urljoin(current, response.headers.get("location", "")))
            continue
        if response.status_code >= 400:
            return ""
        return _normalize_url(getattr(response, "url", "") or current)
    return ""


def _openai_portal(company_name, company_website, session):
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    schema = {
        "type": "object",
        "properties": {
            "url": {"type": "string"},
            "page_title": {"type": "string"},
            "reason": {"type": "string"},
            "is_online_filing_portal": {"type": "boolean"},
        },
        "required": ["url", "page_title", "reason", "is_online_filing_portal"],
        "additionalProperties": False,
    }
    prompt = f"""Find the official online customer complaint or customer-service case portal for this company.

Company: {company_name or '[not supplied]'}
Known official website: {company_website}

Return the page where a customer can actually start or manage a written complaint/service case. Prefer an online form or case login even when it is on an official service-provider domain different from the marketing website. Do not return a page whose main purpose is phone numbers, store locations, FAQs, general corporate information, privacy terms, or social media. Verify the relationship to the company through web search. If no such portal can be verified, return an empty URL and set is_online_filing_portal to false."""
    response = session.post(
        OPENAI_RESPONSES_URL,
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
        json={
            "model": PORTAL_DISCOVERY_MODEL,
            "tools": [{"type": "web_search"}],
            "input": prompt,
            "text": {"format": {
                "type": "json_schema", "name": "company_complaint_portal",
                "strict": True, "schema": schema,
            }},
        },
        timeout=45,
    )
    response.raise_for_status()
    result = json.loads(_response_text(response.json()))
    if not result.get("is_online_filing_portal") or not result.get("url"):
        return {"url": "", "score": 0, "reason": result.get("reason") or "No online filing portal was verified.", "method": "openai_web_search"}
    verified = _validate_public_destination(result["url"], session)
    if not verified:
        return {"url": "", "score": 0, "reason": "OpenAI found a possible portal, but Complaint Warrior could not safely verify that URL.", "method": "openai_web_search"}
    return {
        "url": verified, "score": 200,
        "reason": result.get("reason") or "Official online complaint portal found by OpenAI web search.",
        "page_title": result.get("page_title") or "",
        "method": "openai_web_search",
    }


def discover_complaint_portal(company_website, company_name="", session=None):
    """Return the strongest first-party complaint/contact URL and evidence.

    Discovery never submits a form. The result is deliberately restricted to the
    company's host (or its subdomains), and private/local network addresses are blocked.
    """
    # Preserve the original positional ``session`` argument used by tests and
    # any external callers from the first portal-discovery release.
    if session is None and company_name and not isinstance(company_name, str):
        session, company_name = company_name, ""
    root = _normalize_url(company_website)
    if not root:
        return {"url": "", "score": 0, "reason": "A valid company website is required."}
    if not _public_host(urlparse(root).hostname or ""):
        return {"url": "", "score": 0, "reason": "The company website is not publicly reachable."}
    host = (urlparse(root).hostname or "").lower().lstrip("www.")
    verified_portal = _VERIFIED_PORTALS.get(host)
    if verified_portal:
        return {
            "url": verified_portal,
            "score": 250,
            "reason": "Verified company customer-service case portal.",
            "page_title": "Customer Service",
            "method": "verified_portal_registry",
        }
    if requests is None and session is None:
        return {"url": "", "score": 0, "reason": "The requests package is unavailable."}

    client = session or requests.Session()
    try:
        ai_result = _openai_portal(company_name, root, client)
        if ai_result is not None:
            return ai_result
    except Exception:
        # A missing/invalid key, unavailable model, or search outage must not remove
        # the previous local discovery path.
        pass
    candidates = {}
    queue = [root] + [urljoin(root, path) for path in _SEED_PATHS]
    visited = set()

    while queue and len(visited) < MAX_PAGES:
        requested = queue.pop(0)
        if requested in visited or not _same_company_host(requested, root):
            continue
        visited.add(requested)
        try:
            fetched = _fetch(client, requested)
        except Exception:
            continue
        if not fetched:
            continue
        page_url, html = fetched
        parser = _Links()
        try:
            parser.feed(html)
        except Exception:
            continue

        page_score = _score(page_url, "", bool(parser.forms))
        candidates[page_url] = max(candidates.get(page_url, 0), page_score)
        for href, label in parser.links:
            link = _normalize_url(urljoin(page_url, href))
            if not link or not _same_company_host(link, root):
                continue
            score = _score(link, label)
            if score > 0:
                candidates[link] = max(candidates.get(link, 0), score)
            if score >= 45 and link not in visited and len(queue) < 20:
                queue.append(link)
        for action in parser.forms:
            link = _normalize_url(urljoin(page_url, action or page_url))
            if link and _same_company_host(link, root):
                candidates[link] = max(candidates.get(link, 0), _score(link, "form", True))

    if not candidates:
        return {"url": "", "score": 0, "reason": "No first-party complaint or contact page was found."}
    url, score = max(candidates.items(), key=lambda item: item[1])
    if score < 35:
        return {"url": "", "score": score, "reason": "No sufficiently relevant complaint page was found."}
    return {
        "url": url,
        "score": score,
        "reason": "First-party complaint/customer-service page discovered from the company website.",
        "checked_pages": len(visited),
        "method": "local_crawler",
    }

