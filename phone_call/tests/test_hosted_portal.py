import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cw_extension_bridge as bridge
import cw_hosted_portal as hosted
from storage import ComplaintStore


PORTAL = "https://support.example.com/complaints"
FIELDS = [{"label": "Tell us what went wrong", "key": "complaint.narrative"}]
FORM_RESULT = {"status": "form_found", "form_url": PORTAL, "fields": FIELDS}


class WireResponse:
    status_code = 200

    def __init__(self, value=None, events=()):
        self.value = value
        self.events = events

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def json(self):
        return self.value

    def iter_lines(self):
        for event in self.events:
            yield b"data: " + json.dumps(event).encode()
            yield b""


class BrowserWire:
    def __init__(self, origin, interrupted=False, auth=False):
        self.origin = origin
        self.interrupted = interrupted
        self.auth = auth
        self.approved = False
        self.streams = 0
        self.requests = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def request(self, method, url, **options):
        path = url.removeprefix(hosted.SESSIONS_URL)
        self.requests.append((method, path, options))
        if not path and method == "POST":
            return WireResponse({"id": "sess_test"})
        if method == "DELETE":
            return WireResponse({"deleted": True})
        if method == "POST" and path.endswith("/events"):
            if options["json"]["events"][0].get("response"):
                self.approved = True
            return WireResponse()
        if method == "GET" and path.endswith("/events"):
            self.streams += 1
            return WireResponse(events=[] if self.interrupted else [
                {"type": "agent.session.requires_action"},
                {"type": "agent.session.turn.output_text.done", "text": json.dumps(FORM_RESULT)},
                {"type": "agent.session.turn.completed"},
            ])
        if path == "/sess_test":
            request = {"type": "browser_authentication"} if self.auth else {
                "type": "browser_origin_access", "origin": self.origin,
            }
            return WireResponse({"required_actions": [] if self.approved or self.interrupted else [{
                "type": "computer_use_approval_request", "request_id": "approval_test", "request": request,
            }]})
        if path == "/sess_test/turns?limit=1":
            return WireResponse({"data": [{"id": "turn_test", "status": "completed"}]})
        if path == "/sess_test/turns/turn_test/items?order=desc&limit=30":
            return WireResponse({"data": [{"type": "message", "role": "assistant", "content": [
                {"type": "output_text", "text": json.dumps(FORM_RESULT)},
            ]}]})
        raise AssertionError((method, path))

    def inputs(self):
        return [
            options["json"]["events"][0]
            for method, path, options in self.requests
            if method == "POST" and path.endswith("/events")
        ]


class HostedInspectionTests(unittest.TestCase):
    def run_inspection(self, wire, *, action=None):
        job = hosted.PortalInspection(PORTAL + "?reference=private-reference#partner")
        with patch.dict("os.environ", {"CW_HOSTED_PORTAL_ENABLED": "1", "CW_HOSTED_PORTAL_API_KEY": "test-key"}), \
                patch.object(hosted, "_public_host", return_value=True), \
                patch.object(hosted.requests, "Session", return_value=wire):
            job.start()
            with job._condition:
                try:
                    if action:
                        self.assertTrue(job._condition.wait_for(lambda: job.snapshot.approval_id, timeout=2))
                        self.assertFalse(wire.approved)
                        action(job)
                    self.assertTrue(job._condition.wait_for(lambda: job.snapshot.done, timeout=2))
                finally:
                    job.cancel()
        return job.snapshot

    def test_explicit_origin_approval_yields_same_site_matches_and_cleans_up(self):
        wire = BrowserWire("https://support.example.com")
        view = self.run_inspection(wire, action=lambda job: job.approve("approval_test"))
        self.assertEqual(view.guide, FORM_RESULT)
        self.assertTrue(view.cleanup_confirmed)
        create = wire.requests[0][2]
        self.assertEqual(create["headers"]["OpenAI-Beta"], "agents=v1")
        self.assertEqual(create["json"]["agent"]["tools"][0]["type"], "computer_use")
        self.assertEqual(create["json"]["environment"]["network"],
                         {"access": "restricted", "allowed_domains": ["support.example.com"]})
        self.assertNotIn("private-reference", repr(wire.requests))
        self.assertEqual(wire.inputs()[1]["response"]["decision"], "approve")
        self.assertEqual([request[:2] for request in wire.requests][-1], ("DELETE", "/sess_test"))

    def test_foreign_origins_and_login_never_get_credentials_or_approval(self):
        foreign = BrowserWire("https://different.example.com")
        self.assertTrue(self.run_inspection(foreign).error)
        self.assertEqual(foreign.inputs()[1]["response"]["decision"], "deny")
        login = BrowserWire("https://support.example.com", auth=True)
        self.assertEqual(self.run_inspection(login).guide["status"], "login_required")
        self.assertEqual(login.inputs()[1]["response"], {"type": "browser_authentication", "action": "cancel"})
        for wire in (foreign, login):
            self.assertEqual(wire.inputs()[-1], {"type": "agent.session.input.cancel"})
            self.assertEqual(wire.requests[-1][:2], ("DELETE", "/sess_test"))

    def test_cancel_during_origin_prompt_never_sends_approval(self):
        wire = BrowserWire("https://support.example.com")
        view = self.run_inspection(wire, action=lambda job: job.cancel())
        self.assertFalse(view.guide)
        self.assertFalse(wire.approved)
        self.assertEqual(wire.inputs()[-1], {"type": "agent.session.input.cancel"})
        self.assertEqual(wire.requests[-1][:2], ("DELETE", "/sess_test"))

    def test_reconnect_recovers_same_turn_without_sending_input_twice(self):
        wire = BrowserWire("https://support.example.com", interrupted=True)
        self.assertEqual(self.run_inspection(wire).guide, FORM_RESULT)
        self.assertEqual(wire.streams, 2)
        self.assertEqual(len(wire.inputs()), 1)

    def test_rejects_non_https_and_non_portal_results(self):
        for url in ("http://example.com/", "https://localhost/", "https://127.0.0.1/",
                    "https://@example.com/", "https://example.com:8080/"):
            self.assertEqual(hosted.inspection_url(url), "", url)
        self.assertEqual(hosted.inspection_url(PORTAL + "?private=1#notes"), PORTAL)
        with self.assertRaises(hosted.PortalInspectionError):
            hosted._guide(json.dumps({**FORM_RESULT, "form_url": "https://other.example.com"}), PORTAL)

    def test_browser_link_uses_the_current_form_only_on_the_saved_portal_origin(self):
        portal = "https://budget.us.abgcustomerservice.com/login"
        form = "https://budget.us.abgcustomerservice.com/createTicket"
        self.assertEqual(hosted.portal_inspection_target(portal, form + "?reference=private#notes"), form)
        self.assertEqual(hosted.portal_inspection_target(portal, "https://unrelated.example.com/form"), portal)
        self.assertEqual(hosted.portal_inspection_target("", form), "")


class HostedFieldPlanBridgeTests(unittest.TestCase):
    def test_reviewed_plan_requires_same_case_portal_and_sign_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "tokens.sqlite"
            cases = ComplaintStore(str(Path(tmp) / "cases.sqlite"))
            raw = {"company_website": "https://example.com", "complaint_raw": "A complaint",
                   "contact_discovery": {"complaint_portal": {
                       "company_website": "https://example.com", "url": PORTAL,
                   }}}
            sessions = {"alice-1": "a@example.com", "alice-2": "a@example.com", "bob": "b@example.com"}
            cases.upsert("a@example.com", "1", raw)
            cases.upsert("a@example.com", "2", raw)
            cases.upsert("b@example.com", "1", raw)
            with patch.object(bridge, "session_email", side_effect=lambda secret, path: sessions.get(secret)):
                for secret in sessions:
                    bridge.activate(secret, "1", cases.db_path, db)
                bridge.approve_hosted_field_plan("alice-1", "1", cases.db_path, PORTAL, FORM_RESULT, db)
                self.assertEqual(bridge.selected_payload("alice-1", db, "0.4.2")["hosted_field_plan"],
                                 {"url": PORTAL, "fields": FIELDS})
                for secret, version in (("alice-1", "0.4.1"), ("alice-2", "0.4.2"), ("bob", "0.4.2")):
                    self.assertNotIn("hosted_field_plan", bridge.selected_payload(secret, db, version))
                bridge.activate("alice-1", "2", cases.db_path, db)
                self.assertNotIn("hosted_field_plan", bridge.selected_payload("alice-1", db, "0.4.2"))
                bridge.activate("alice-1", "1", cases.db_path, db)
                cases.upsert("a@example.com", "1", {**raw, "company_website": "https://changed.example.com"})
                self.assertNotIn("hosted_field_plan", bridge.selected_payload("alice-1", db, "0.4.2"))

    def test_signed_in_labels_are_bound_to_the_same_session_case_and_form(self):
        portal = "https://support.example.com/login"
        fields = [{"label": "Tell us what went wrong", "kind": "textarea"}]
        data = {"complaint_id": "1", "form_url": PORTAL + "?session=private", "fields": fields}
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "tokens.sqlite"
            cases = ComplaintStore(str(Path(temp) / "cases.sqlite"))
            raw = {"company_website": "https://example.com", "contact_discovery": {
                "complaint_portal": {"company_website": "https://example.com", "url": portal}}}
            sessions = {"alice-1": "a@example.com", "alice-2": "a@example.com", "bob": "b@example.com"}
            cases.upsert("a@example.com", "1", raw)
            cases.upsert("b@example.com", "1", raw)
            with patch.object(bridge, "session_email", side_effect=lambda secret, path: sessions.get(secret)):
                bridge.activate("alice-1", "1", cases.db_path, db)
                result = bridge.store_form_scan("alice-1", data, db)
                self.assertEqual(result["form_url"], PORTAL)
                args = ("1", cases.db_path, portal, PORTAL, result["scan_id"], db)
                self.assertEqual(bridge.read_form_scan("alice-1", *args), fields)
                for other in ("alice-2", "bob"):
                    with self.assertRaises(LookupError):
                        bridge.read_form_scan(other, *args)
                with self.assertRaises(LookupError):
                    bridge.read_form_scan("alice-1", *args[:3], portal, *args[4:])
                for input_fields in ([{**fields[0], "value": "a private value"}],
                                     [{"label": "Password", "kind": "password"}]):
                    with self.assertRaises(ValueError):
                        bridge.store_form_scan("alice-1", {**data, "fields": input_fields}, db)
                for url in (portal, "https://other.example.com/complaints"):
                    with self.assertRaises(ValueError):
                        bridge.store_form_scan("alice-1", {**data, "form_url": url}, db)

    def test_local_matching_sends_only_labels_and_resolves_valid_indices(self):
        fields = [{"label": "Tell us what went wrong", "kind": "textarea"}]
        payload = {"output_text": json.dumps({"fields": [
            {"index": 0, "key": "complaint.narrative"}, {"index": 99, "key": "consumer.email"},
        ]})}
        with patch.dict("os.environ", {"CW_HOSTED_PORTAL_ENABLED": "1", "CW_HOSTED_PORTAL_API_KEY": "test-key"}), \
                patch.object(hosted.requests, "post", return_value=WireResponse(payload)) as post:
            self.assertEqual(hosted.match_local_form(PORTAL, fields), FORM_RESULT)
            self.assertEqual(post.call_args.args, (hosted.RESPONSES_URL,))
            request = post.call_args.kwargs["json"]
            self.assertFalse(request["store"])
            self.assertEqual(json.loads(request["input"]), fields)
            self.assertNotIn(PORTAL, json.dumps(request))

    def test_automatic_match_respects_current_case_and_saved_portal(self):
        labels = [{"label": FIELDS[0]["label"], "kind": "textarea"}]
        request = {"complaint_id": "1", "form_url": PORTAL, "fields": labels}
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "tokens.sqlite"
            cases = ComplaintStore(str(Path(temp) / "cases.sqlite"))
            user = "a@example.com"
            case = {"company_website": "https://example.com", "complaint_raw": "A complaint",
                    "contact_discovery": {"complaint_portal": {
                        "company_website": "https://example.com", "url": PORTAL + "?private=1"}}}
            cases.upsert(user, "1", case)
            cases.upsert(user, "2", case)
            with patch.object(bridge, "session_email", return_value=user), \
                    patch.object(hosted, "match_local_form", return_value=FORM_RESULT) as match:
                bridge.activate("alice", "1", cases.db_path, db)
                self.assertEqual(bridge.selected_payload("alice", db, "0.4.6")["portal_url"], PORTAL)
                self.assertEqual(bridge.match_form_scan("alice", request, db), FORM_RESULT)
                match.assert_called_once_with(PORTAL, labels, timeout=(4, 24))
                with self.assertRaises(ValueError):
                    bridge.match_form_scan("alice", {**request, "form_url": "https://other.example.com/"}, db)
                with self.assertRaises(LookupError):
                    bridge.match_form_scan("alice", {**request, "complaint_id": "2"}, db)

                def change_case(*args, **kwargs):
                    bridge.activate("alice", "2", cases.db_path, db)
                    return FORM_RESULT

                match.side_effect = change_case
                with self.assertRaises(LookupError):
                    bridge.match_form_scan("alice", request, db)
