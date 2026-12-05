import tempfile
import unittest
from pathlib import Path
import sys
import types
from unittest.mock import patch

fake_auth = types.ModuleType("cw_auth")
fake_auth.TOKEN_DB = "unused.sqlite"
fake_auth.is_local_account = lambda _email: False
fake_auth.session_email = lambda _secret, _token_db: None
sys.modules.setdefault("cw_auth", fake_auth)

import cw_extension_bridge as bridge


class ExtensionReadinessTests(unittest.TestCase):
    def test_requires_compatible_extension_or_confirmation(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            token_db = Path(temporary_directory) / "tokens.sqlite"
            with patch.object(bridge, "session_email", return_value="user@example.com"):
                self.assertFalse(bridge.extension_ready("secret", token_db))
                bridge._record_extension_client("user@example.com", "0.4.0", token_db)
                self.assertFalse(bridge.extension_ready("secret", token_db))
                bridge._record_extension_client("user@example.com", "0.4.1", token_db)
                self.assertTrue(bridge.extension_ready("secret", token_db))

    def test_user_confirmation_is_persistent(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            token_db = Path(temporary_directory) / "tokens.sqlite"
            with patch.object(bridge, "session_email", return_value="user@example.com"):
                bridge.confirm_extension_installed("secret", token_db)
                self.assertTrue(bridge.extension_ready("secret", token_db))

    def test_readiness_telemetry_failure_does_not_block_payload(self):
        with patch.object(bridge, "session_email", return_value="user@example.com"), \
             patch.object(bridge, "_record", return_value={"subject": "Complaint"}), \
             patch.object(bridge, "_record_extension_client", side_effect=__import__("sqlite3").OperationalError("readonly")), \
             patch.dict(sys.modules, {
                 "cw_export": types.SimpleNamespace(
                     from_native=lambda raw, email: {"complaint.subject": raw["subject"]},
                     build_export=lambda complaint_id, values: __import__("json").dumps({
                         "schema": "cw.form-assistant.v1",
                         "complaint_id": complaint_id,
                         "values": values,
                     }).encode(),
                 ),
                 "cw_attachment_facts": types.SimpleNamespace(
                     enrich_values_from_attachments=lambda raw, values: values
                 ),
             }):
            with tempfile.TemporaryDirectory() as temporary_directory:
                token_db = Path(temporary_directory) / "tokens.sqlite"
                import sqlite3
                with sqlite3.connect(token_db) as db:
                    db.execute(
                        "CREATE TABLE cw_extension_selection (session_digest TEXT, user_email TEXT, complaint_id TEXT, source_path TEXT, updated_at REAL)"
                    )
                    db.execute(
                        "INSERT INTO cw_extension_selection VALUES (?, ?, ?, ?, ?)",
                        (__import__("hashlib").sha256(b"secret").hexdigest(), "user@example.com", "case-1", "unused", __import__("time").time()),
                    )
                payload = bridge.selected_payload("secret", token_db, "0.4.1")
                self.assertEqual(payload["values"]["complaint.subject"], "Complaint")


if __name__ == "__main__":
    unittest.main()
