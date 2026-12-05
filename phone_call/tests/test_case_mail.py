"""Regression tests for the two sign-in and case-mail paths. All mail transports are local doubles."""
import base64
import os
import re
import smtplib
import sqlite3
import sys
import tempfile
import unittest
from contextlib import ExitStack
from email import policy
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock, patch

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))

import cw_auth
import cw_extension_bridge
from complaint_manager_phone import ComplaintWarriorManager
from text_processor import TextProcessing

with patch.dict(os.environ, {"PUBLIC_BASE": "https://cw.example"}):
    import gmail_oauth_server as auth


class IsolatedTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.enter = stack.enter_context


class AccountTests(IsolatedTest):
    def setUp(self):
        super().setUp()
        tmp = self.enter(tempfile.TemporaryDirectory())
        self.db = str(Path(tmp) / "accounts.sqlite")
        self.enter(patch.object(auth, "DB_PATH", self.db))
        self.base = "https://cw.example"
        self.client = auth.app.test_client()

    def submit(self, client, mode, username, password):
        path = "/auth/account/" + mode
        page = client.get(path, base_url=self.base)
        csrf = re.search(r'name="csrf" value="([^"]+)"', page.text)[1]
        return client.post(path, base_url=self.base, data=dict(username=username, password=password, csrf=csrf))

    def test_registration_login_and_csrf(self):
        flow = self.enter(patch.object(auth.Flow, "from_client_secrets_file"))
        denied = self.client.post("/auth/account/new", base_url=self.base, data=dict(username="alex"))
        self.assertEqual(denied.status_code, 400)
        password = "local test password"
        created = self.submit(self.client, "new", "Alex", password)
        self.assertEqual(created.location, self.base + "/complaint_warrior/")
        self.assertIn("HttpOnly", created.headers.getlist("Set-Cookie")[0])
        secret = self.client.get_cookie(cw_auth.COOKIE_NAME, domain="cw.example").value
        self.assertEqual(cw_auth.session_email(secret, self.db), "cw:alex")
        self.assertEqual(self.client.get("/auth/status", base_url=self.base).json["provider"], "seznam")
        with sqlite3.connect(self.db) as db:
            stored, = db.execute("SELECT password_hash FROM cw_local_accounts").fetchone()
        self.assertNotEqual(stored, password)
        self.assertTrue(cw_auth.check_password_hash(stored, password))
        self.assertIsNone(auth.load_token("cw:alex"))
        self.assertIn("unavailable", self.submit(self.client, "new", "ALEX", password).text)
        other = auth.app.test_client()
        self.assertIn("Incorrect", self.submit(other, "login", "alex", "incorrect").text)
        self.assertEqual(other.get("/auth/status", base_url=self.base).status_code, 401)
        self.assertEqual(self.submit(other, "login", "alex", password).status_code, 302)
        flow.assert_not_called()

    def test_google_sign_in_replaces_local_session_and_preserves_existing_grant(self):
        self.submit(self.client, "new", "alex", "local test password")
        old_secret = self.client.get_cookie(cw_auth.COOKIE_NAME, domain="cw.example").value
        auth.save_token("alex@gmail.com", {"client_id": "id", "refresh_token": "saved-refresh"})
        flow = self.enter(patch.object(auth.Flow, "from_client_secrets_file")).return_value
        flow.authorization_url.return_value = ("https://accounts.example/consent", "test-state")
        flow.code_verifier = "verifier"
        flow.credentials = SimpleNamespace(token="fresh", refresh_token=None, token_uri="https://token.example",
                                           client_id="id", client_secret="secret", scopes=auth.SCOPES)
        self.enter(patch.object(auth, "get_user_email", return_value="alex@gmail.com"))
        self.assertEqual(self.client.get("/auth/start", base_url=self.base).status_code, 302)
        callback = self.client.get("/oauth2callback?state=test-state&code=test-code", base_url=self.base)
        self.assertEqual(callback.status_code, 302)
        self.assertEqual(self.client.get("/auth/status", base_url=self.base).json,
                         {"connected": True, "email": "alex@gmail.com"})
        self.assertEqual(auth.load_token("alex@gmail.com")["refresh_token"], "saved-refresh")
        self.assertIsNone(cw_auth.session_email(old_secret, self.db))


class MailTests(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.tmp = Path(self.enter(tempfile.TemporaryDirectory()))
        self.env = {"CW_DB_PATH": str(self.tmp / "gmail.sqlite"), "CW_COMPANIES_DB": str(self.tmp / "companies.sqlite"),
                    "CW_SEZNAM_MAILBOX": "office@cases.example", "CW_SEZNAM_PASSWORD": "test credential",
                    "CW_SEZNAM_REPLY_DOMAIN": "cases.example", "CW_DEPLOY_ENV": "prod", "PUBLIC_BASE": "https://cw.example",
                    "CW_SEZNAM_CASE_DB": str(self.tmp / "seznam" / "cases.sqlite")}
        self.enter(patch.dict(os.environ, self.env))
        self.enter(patch("complaint_manager_phone.COMPANIES_DB_PATH", self.env["CW_COMPANIES_DB"]))
        self.enter(patch("text_processor._maybe_openai_client", return_value=None))
        self.google = self.enter(patch("complaint_manager_phone.build_gmail_service",
                                             side_effect=AssertionError("unexpected Gmail access")))
        self.smtp = self.enter(patch("seznam_mail.smtplib.SMTP_SSL")).return_value
        self.imap = self.enter(patch("seznam_mail.imaplib.IMAP4_SSL")).return_value.__enter__.return_value
        self.imap.select.return_value = ("OK", [b"0"])
        self.imap.response.return_value = ("UIDVALIDITY", [b"12"])
        self.wire = {}

        def uid(command, arg, *criteria):
            if command == "SEARCH":
                self.assertIn("In-Reply-To", criteria)
                return "OK", [b" ".join(self.wire)]
            self.assertEqual((command, criteria), ("FETCH", ("(BODY.PEEK[])",)))
            return "OK", [(b"BODY[]", self.wire[arg])]
        self.imap.uid.side_effect = uid

    def manager(self, owner):
        provider = "seznam" if owner.startswith("cw:") else "gmail"
        mgr = ComplaintWarriorManager(TextProcessing(), gmail_user_key=owner, mail_provider=provider)
        mgr.set_user(owner)
        return mgr

    def demand(self, mgr):
        case = mgr.add_complaint("Missing delivery", "The shipment never arrived. " * 85, mgr.user_email, "Alex",
                                 company_name="Test Shop", company_email="service@shop.example",
                                 company_phone="+1 202 555 0111", company_website="https://shop.example")
        tid = next(iter(case.threads))
        mgr.draft_reply_now(case.complaint_id, tid)
        return case.complaint_id, tid

    def deliver(self, recipient, body, *, ref=None, html=False, attachment=None):
        msg = EmailMessage(policy=policy.SMTP)
        msg["From"] = "support@shop.example"
        msg["To"] = recipient
        msg["Subject"] = "Re: Missing delivery"
        uid = str(len(self.wire) + 1)
        msg["Message-ID"] = "<in-" + uid + "@shop.example>"
        if ref:
            msg["In-Reply-To"] = ref
        msg.set_content(body, subtype="html" if html else "plain")
        if attachment:
            msg.add_attachment(attachment, maintype="application", subtype="pdf", filename="reply.pdf")
        self.wire[uid.encode()] = msg.as_bytes()

    def test_full_conversation_is_routed_to_one_owner_and_survives_reload(self):
        alice, bob = self.manager("cw:alice"), self.manager("cw:bob")
        a, b = self.demand(alice), self.demand(bob)
        evidence = self.tmp / "evidence.pdf"
        evidence.write_bytes(b"test evidence")
        receipt = alice.send_selected_drafts(*a, [0], [str(evidence)])
        first = self.smtp.send_message.call_args.args[0]
        self.assertEqual(self.smtp.send_message.call_args.kwargs,
                         {"from_addr": "office@cases.example", "to_addrs": ["service@shop.example"]})
        self.assertEqual(alice.send_selected_drafts(*a, [0]), receipt)
        self.assertEqual(self.smtp.send_message.call_count, 1)
        bob.send_selected_drafts(*b, [0])
        alias, other_alias = str(first["Reply-To"]), str(self.smtp.send_message.call_args.args[0]["Reply-To"])
        self.assertNotEqual(alias, other_alias)
        same_owner = self.demand(alice)
        alice.send_selected_drafts(*same_owner, [0])
        other_thread = str(self.smtp.send_message.call_args.args[0]["Reply-To"])
        self.assertNotEqual(alias, other_thread)

        full = "Shipment details " * 150
        self.deliver(alias, "<div>" + full + "END</div>", html=True, attachment=b"reply attachment")
        self.deliver(other_alias, "Bob's private response")
        self.deliver(other_thread, "A separate complaint")
        self.deliver("office@cases.example", "Ticketing system changed the address", ref=receipt[0]["id"])
        self.deliver("office@cases.example", "Unrelated mail with the same subject")
        self.deliver(alias + ", " + other_alias, "Ambiguous addressing")
        mail = alice.case_mailbox(*a)
        mail.sync()
        mail.sync()
        self.imap.response.return_value = ("UIDVALIDITY", [b"20"])
        mail.sync()
        self.imap.select.assert_called_with("INBOX", readonly=True)
        sent, incoming, by_ref = self.manager("cw:alice").case_mailbox(*a).history()
        self.assertEqual(incoming.text, full + "END")
        self.assertIn("Ticketing system", by_ref.text)
        self.assertGreater(len(sent.text), 1000)
        self.assertEqual(next(sent.email.iter_attachments()).get_payload(decode=True), b"test evidence")
        self.assertEqual(next(incoming.email.iter_attachments()).get_payload(decode=True), b"reply attachment")
        self.assertEqual([m.text for m in bob.case_mailbox(*b).history() if m.direction == "in"], [])
        bob.case_mailbox(*b).sync()
        self.assertEqual(bob.case_mailbox(*b).history()[-1].text, "Bob's private response")
        self.assertNotIn(a[0], bob.complaints)
        with self.assertRaises(KeyError):
            bob.case_mailbox(*a)
        with self.assertRaises(PermissionError):
            alice.case_mailbox(a[0], same_owner[1])
        self.assertEqual(self.manager("alice@gmail.com").list_complaints(), [])
        secret_db = str(self.tmp / "sessions.sqlite")
        secret = cw_auth.create_session("cw:alice", secret_db)
        cw_extension_bridge.activate(secret, a[0], alice.complaint_db_path, secret_db)
        values = cw_extension_bridge.selected_payload(secret, secret_db)["values"]
        self.assertEqual(values["consumer.email"], "")
        self.assertEqual(values["business.email"], "service@shop.example")
        alice.delete_complaint(a[0])
        self.assertEqual(mail.history(), [])
        self.assertEqual(len(bob.case_mailbox(*b).history()), 2)
        self.google.assert_not_called()

    def test_workflow_handles_each_reply_once(self):
        mgr = self.manager("cw:alice")
        case = self.demand(mgr)
        mgr.send_selected_drafts(*case, [0])
        mail = mgr.case_mailbox(*case)
        self.deliver(str(self.smtp.send_message.call_args.args[0]["Reply-To"]), "We are looking into your order.")
        mail.sync()
        status = mgr.get_phone_followup_status(*case, days_without_reply=0)
        self.assertFalse(status["due"])
        self.assertTrue(status["latest_reply_ts"])
        with self.assertRaises(RuntimeError):
            with mail.next_reply() as entry:
                self.assertIsNotNone(entry)
                with mgr.case_mailbox(*case).next_reply() as concurrent:
                    self.assertIsNone(concurrent)
                raise RuntimeError("interrupted workflow")
        mgr.poll_once()
        mgr.poll_once()
        events = [e for e in mgr.get_complaint(case[0]).activities if e["kind"] == "received"]
        self.assertEqual(len(events), 1)
        self.assertIn("looking into", events[0]["detail"])
        self.assertEqual(self.smtp.send_message.call_count, 1)
        with mail.next_reply() as entry:
            self.assertIsNone(entry)
        self.google.assert_not_called()

    def test_smtp_retry_distinguishes_rejection_from_uncertain_delivery(self):
        mgr = self.manager("cw:alice")
        case = self.demand(mgr)
        with patch.dict(os.environ, {"CW_SEZNAM_PASSWORD": ""}), self.assertRaisesRegex(RuntimeError, "configure"):
            mgr.send_selected_drafts(*case, [0])
        self.smtp.send_message.side_effect = smtplib.SMTPDataError(550, b"rejected")
        with self.assertRaises(smtplib.SMTPDataError):
            mgr.send_selected_drafts(*case, [0])
        self.assertEqual(mgr.case_mailbox(*case).history(), [])
        self.smtp.send_message.side_effect = smtplib.SMTPServerDisconnected("dropped after DATA")
        with self.assertRaisesRegex(RuntimeError, "confirm delivery"):
            mgr.send_selected_drafts(*case, [0])
        self.smtp.send_message.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "unconfirmed"):
            mgr.send_selected_drafts(*case, [0])
        self.assertEqual(self.smtp.send_message.call_count, 2)
        self.assertEqual(mgr.case_mailbox(*case).history()[0].status, "unconfirmed")
        self.google.assert_not_called()

    def test_gmail_case_keeps_its_native_thread_and_uses_google(self):
        svc = MagicMock()
        self.google.side_effect = None
        self.google.return_value = svc
        self.enter(patch("complaint_manager_phone.ensure_label", return_value="cw-label"))
        gmail = self.manager("alice@gmail.com")
        case = self.demand(gmail)
        send = svc.users().messages().send
        send.return_value.execute.return_value = {"id": "message-one", "threadId": "gmail-thread"}
        gmail.send_selected_drafts(*case, [0])
        self.assertNotIn("threadId", send.call_args.kwargs["body"])
        restored = self.manager("alice@gmail.com")
        self.assertIn("gmail-thread", restored.get_complaint(case[0]).threads)
        restored.send_selected_drafts(case[0], "gmail-thread", [0])
        self.assertEqual(send.call_args.kwargs["body"]["threadId"], "gmail-thread")
        svc.users().threads().get.return_value.execute.return_value = {"messages": [{
            "id": "gmail-reply", "labelIds": ["INBOX"], "internalDate": "1",
            "payload": {"headers": [{"name": "From", "value": "service@shop.example"}],
                        "body": {"data": base64.urlsafe_b64encode(b"Your parcel is on its way.").decode()}},
        }]}
        restored.poll_once()
        svc.users().threads().get.assert_called_with(userId="me", id="gmail-thread", format="full")
        svc.users().messages().modify.assert_called_once_with(userId="me", id="gmail-reply",
                                                             body={"addLabelIds": ["cw-label"]})
        self.smtp.send_message.assert_not_called()
        self.imap.login.assert_not_called()

    def test_trusted_automatic_reply_is_threaded_and_cannot_replay_as_a_manual_send(self):
        mgr = self.manager("cw:alice")
        case = self.demand(mgr)
        mgr.set_auto_send_policy(case[0], "auto_send")
        with patch.dict(os.environ, {"CW_DEPLOY_ENV": "dev"}):
            preview = mgr.get_outbound_recipient_preview(*case)
            mgr.send_selected_drafts(*case, [0])
        first = self.smtp.send_message.call_args.args[0]
        self.assertTrue(preview["test_redirect"])
        self.assertEqual(self.smtp.send_message.call_args.kwargs["to_addrs"], [preview["actual_recipient"]])
        self.deliver(str(first["Reply-To"]), "We are looking into your order.")
        mgr.automated_step(trusted=True)
        followup = self.smtp.send_message.call_args.args[0]
        self.assertEqual(followup["Reply-To"], first["Reply-To"])
        self.assertEqual(followup["In-Reply-To"], "<in-1@shop.example>")
        self.assertIn(str(first["Message-ID"]), str(followup["References"]))
        mgr.send_selected_drafts(*case, [0])
        mgr.automated_step(trusted=True)
        self.assertEqual(self.smtp.send_message.call_count, 2)
        self.google.assert_not_called()

    def test_streamlit_signup_and_private_case_correspondence(self):
        import streamlit as st
        from streamlit.testing.v1 import AppTest

        source = str(APP / "cw_app_phone.py")
        anon = AppTest.from_file(source).run()
        self.assertFalse(anon.exception)
        links = {button.label: button.url for button in anon.get("link_button")}
        self.assertEqual(links["New account"], "https://cw.example/auth/account/new")
        self.assertEqual(links["Sign in with Google"], "https://cw.example/auth/start")
        self.assertEqual(links["Sign in to Complaint Warrior"], "https://cw.example/auth/account/login")

        alice = self.manager("cw:alice")
        case = self.demand(alice)
        alice.send_selected_drafts(*case, [0])
        self.deliver(str(self.smtp.send_message.call_args.args[0]["Reply-To"]),
                     "Private company reply", attachment=b"reply attachment")
        db = str(self.tmp / "sessions.sqlite")
        self.enter(patch.object(cw_auth, "TOKEN_DB", db))
        token = cw_auth.create_session("cw:alice", db)
        cookies = self.enter(patch.object(type(st.context), "cookies", new_callable=PropertyMock))
        cookies.return_value = {cw_auth.COOKIE_NAME: token}
        app = AppTest.from_file(source).run()
        self.assertFalse(app.exception)
        self.assertIn("Case correspondence", [h.value for h in app.subheader])
        self.assertIn("Private company reply", [t.value for t in app.text])
        self.assertIn("Download attachment", [b.label for b in app.get("download_button")])
        self.assertIn("Check for replies", [b.label for b in app.button])
        self.assertNotIn("Gmail", [h.value for h in app.header])

        cookies.return_value = {cw_auth.COOKIE_NAME: cw_auth.create_session("cw:bob", db)}
        app.run()
        self.assertFalse(app.exception)
        self.assertNotIn("Private company reply", [t.value for t in app.text])
        cookies.return_value = {cw_auth.COOKIE_NAME: token}
        cw_auth.revoke_session(token, db)
        app.run()
        self.assertIn("Sign in with Google", [b.label for b in app.get("link_button")])
        self.assertNotIn("Case correspondence", [h.value for h in app.subheader])
        self.google.assert_not_called()


if __name__ == "__main__":
    unittest.main()
