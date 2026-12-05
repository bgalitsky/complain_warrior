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


if __name__ == "__main__":
    unittest.main()
