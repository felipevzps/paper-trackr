from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import os
from pathlib import Path
import smtplib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml
from paper_trackr.core import actions, configure_email as email, mailer


class CredentialTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / "config/accounts.yml"
        self.legacy = self.root / "old.yml"
        self.data = {"sender": {"email": "sender@example.invalid", "password": "canary-1234"},
                     "receiver": [{"email": "recipient@example.invalid"}]}
        self.legacy.write_text(yaml.safe_dump(self.data))
        self.legacy.chmod(0o600)
        self.enterContext(patch.object(email, "ACCOUNTS_FILE", self.config))
        self.enterContext(patch.object(actions, "check_library"))
        self.smtp = self.enterContext(patch("smtplib.SMTP_SSL"))
        self.store = self.enterContext(patch.object(email, "native_store")).return_value
        self.secrets = {}
        self.store.set_password.side_effect = lambda service, key, data: self.secrets.update({key: data})
        self.store.get_password.side_effect = lambda service, key: self.secrets[key]
        self.output = StringIO()
        self.enterContext(redirect_stdout(self.output))
        self.enterContext(redirect_stderr(self.output))

    def invoke(self, *args):
        with patch.object(sys, "argv", ["paper-trackr", "configure", *args]):
            actions.main()

    def assert_clean(self, extra=""):
        output = extra + self.output.getvalue()
        if self.config.exists():
            output += self.config.read_text()
        for value in ("canary-1234", "sender@example.invalid", "recipient@example.invalid"):
            self.assertNotIn(value, output)

    def test_no_account_is_optional_only_for_search(self):
        self.assertIsNone(email.get_email_config(optional=True))
        with self.assertRaises(SystemExit):
            self.invoke("--check")
        self.store.get_password.assert_not_called()
        self.smtp.assert_not_called()

    def test_missing_service_credential_stops_before_search(self):
        self.config.parent.mkdir()
        self.config.write_text("provider: service")
        self.config.chmod(0o600)
        with (patch.dict(os.environ, CREDENTIALS_DIRECTORY=str(self.root)),
              patch.object(sys, "argv", ["paper-trackr"]),
              patch.object(actions, "run_search") as search,
              patch.object(actions.settings, "resolve", return_value=None),
              self.assertRaises(SystemExit)):
            actions.main()
        search.assert_not_called()
        self.smtp.assert_not_called()

    def test_import_readback_without_smtp(self):
        original = self.legacy.read_bytes()
        self.invoke("--import-legacy", str(self.legacy))
        self.invoke("--check")
        self.assertEqual(email.get_email_config()[1], "canary-1234")
        self.assertEqual(self.legacy.read_bytes(), original)
        self.smtp.assert_not_called()
        self.assert_clean()

    def test_backend_error_does_not_expose_or_fallback(self):
        self.store.set_password.side_effect = RuntimeError("canary-1234")
        with self.assertRaises(SystemExit) as failure:
            self.invoke("--import-legacy", str(self.legacy))
        self.assertFalse(self.config.exists())
        self.assert_clean(str(failure.exception))

    def test_failed_verification_preserves_reference(self):
        self.invoke("--import-legacy", str(self.legacy))
        original = self.config.read_bytes()
        self.store.get_password.side_effect = RuntimeError("canary-1234")
        with patch.object(email.questionary, "confirm") as confirm, self.assertRaises(SystemExit):
            confirm.return_value.ask.return_value = True
            self.invoke("--import-legacy", str(self.legacy))
        self.assertEqual(original, self.config.read_bytes())
        self.store.delete_password.assert_called_once()
        self.assert_clean()

    def test_plaintext_never_loaded_automatically(self):
        with patch.object(email, "ACCOUNTS_FILE", self.legacy), self.assertRaises(SystemExit):
            self.invoke("--check")
        self.store.get_password.assert_not_called()
        self.smtp.assert_not_called()
        self.assert_clean()

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_scheduled_service_with_private_credentials(self):
        service = self.root / email.CREDENTIAL
        self.legacy.rename(service)
        env = {"HOME": str(self.root), "PAPER_TRACKR_HOME": str(self.root / "user"),
               "CREDENTIALS_DIRECTORY": str(self.root), "PATH": os.environ.get("PATH", "")}
        def cli(*args):
            return subprocess.run([sys.executable, "-B", "-m", "paper_trackr.main", *args],
                                  env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(cli("init").returncode, 0)
        self.assertEqual(cli("configure", "--service-credential").returncode, 0)
        result = cli("configure", "--check")
        self.assertEqual(result.returncode, 0)
        config = self.root / "user/config/accounts.yml"
        self.assert_clean(result.stderr + result.stdout + config.read_text())
        service.chmod(0o644)
        self.assertNotEqual(cli("configure", "--check").returncode, 0)
        env.pop("CREDENTIALS_DIRECTORY")
        self.assertNotEqual(cli("configure", "--check").returncode, 0)

    def test_smtp_failure_redacted(self):
        self.smtp.return_value.__enter__.return_value.login.side_effect = (
            smtplib.SMTPAuthenticationError(535, b"canary-1234"))
        with patch.object(mailer, "compose_email_body", return_value="test"), self.assertRaises(SystemExit) as err:
            mailer.send_email([{}], "sender@example.invalid", "recipient@example.invalid", "canary-1234")
        self.assert_clean(str(err.exception))
        self.assertTrue(self.smtp.call_args.kwargs["context"].check_hostname)
