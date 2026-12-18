import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from wingsdesk.team.credentials import CredentialStore


@unittest.skipUnless(os.name == "posix", "POSIX file permissions")
class CredentialTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = patch.dict(os.environ, HOME=temp.name)
        home.start()
        self.addCleanup(home.stop)
        self.store = CredentialStore("/private/project")

    def test_scope_and_permissions(self):
        self.assertIsNone(self.store.read())
        self.assertFalse(self.store.path.parent.exists())
        self.store.save("https://team", "secret")
        path = self.store.path
        self.assertTrue(path.is_relative_to(Path.home()))
        self.assertNotIn("project", path.name)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertIsNone(CredentialStore("/private/other").read())
        self.assertEqual(CredentialStore("/private/project").read(),
                         {"url": "https://team", "token": "secret"})
        self.store.clear()
        self.store.clear()
        self.assertIsNone(self.store.read())

    def test_replace_failure_keeps_previous(self):
        self.store.save("https://team", "first")
        with patch("wingsdesk.team.credentials.os.replace", side_effect=OSError):
            with self.assertRaises(OSError):
                self.store.save("https://team", "second")
        self.assertEqual(self.store.read()["token"], "first")
        self.assertEqual(list(self.store.path.parent.iterdir()), [self.store.path])

    def test_invalid_and_public_files(self):
        self.store.save("https://team", "first")
        path = self.store.path
        path.chmod(0o644)
        with self.assertRaises(PermissionError):
            self.store.read()
        path.chmod(0o600)
        for data in ("[", "{}", "[]", '{"url":"abc","token":null}'):
            path.write_text(data)
            with self.assertRaises(OSError):
                self.store.read()
        path.parent.chmod(0o755)
        with self.assertRaises(PermissionError):
            self.store.save("https://team", "second")

    def test_link_refused(self):
        path = self.store.path
        self.store.save("https://team", "initial")
        self.store.clear()
        target = Path.home() / "other"
        target.write_text("private")
        path.symlink_to(target)
        with self.assertRaises(OSError):
            self.store.read()
        self.store.clear()
        self.assertEqual(target.read_text(), "private")
        path.parent.rmdir()
        path.parent.symlink_to(Path.home())
        with self.assertRaises(PermissionError):
            self.store.save("https://team", "secret")

    def test_unsupported(self):
        with patch("wingsdesk.team.credentials.os.name", "nt"):
            with self.assertRaises(OSError):
                self.store.save("https://team", "secret")
