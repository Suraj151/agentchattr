"""Offline checks for team hosting and private key persistence."""
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import team_host


class HostTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'room'
        self.args = ['--data-dir', str(self.root)]
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.run = stack.enter_context(patch.object(team_host.uvicorn, 'run'))
        self.output = io.StringIO()
        stack.enter_context(contextlib.redirect_stderr(self.output))
        stack.enter_context(contextlib.redirect_stdout(self.output))

    def test_local_default_and_restart(self):
        team_host.main(self.args)
        token = team_host.owner_token(self.root)
        self.assertEqual(self.run.call_args.kwargs['host'], '127.0.0.1')
        self.assertFalse(self.run.call_args.kwargs['access_log'])
        self.assertFalse(self.run.call_args.kwargs['proxy_headers'])
        team_host.main(self.args)
        self.assertEqual(team_host.owner_token(self.root), token)
        self.assertNotIn(token, self.output.getvalue())
        with patch.object(team_host, "DEFAULT_DIR", self.root):
            self.assertEqual(team_host.local_credentials(), ("http://127.0.0.1:8310", token))
        self.assertEqual(self.run.call_args.args[0].state.owner_token, token)
        (self.root / "owner.key").unlink()
        with self.assertRaises(ValueError):
            team_host.owner_token(self.root)

    def test_refuse_invalid_launch(self):
        for args in (['--host', '0.0.0.0'], ['--host', '::'], ['--host', 'localhost'],
                     ['--port', '65536'], ['--key', 'absent'], ['--cert', 'absent'],
                     ['--cert', 'absent', '--key', 'absent']):
            with self.assertRaises(SystemExit):
                team_host.main(self.args + args)
        self.run.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_lan_uses_tls(self):
        with patch.object(team_host.ssl, 'SSLContext') as ctx:
            team_host.main(self.args + ['--host', '192.0.2.5', '--cert', 'c', '--key', 'k'])
        ctx.return_value.load_cert_chain.assert_called_once_with('c', 'k')
        self.assertEqual(self.run.call_args.kwargs['ssl_keyfile'], 'k')
        self.assertEqual(self.run.call_args.kwargs['ssl_certfile'], 'c')

    def test_damaged_key_is_not_replaced(self):
        team_host.owner_token(self.root)
        key = self.root / 'owner.key'
        key.write_bytes(b'broken')
        with self.assertRaises(ValueError):
            team_host.owner_token(self.root)
        self.assertEqual(key.read_bytes(), b'broken')

    @unittest.skipUnless(os.name == 'posix', 'POSIX permissions')
    def test_reject_public_key_or_directory(self):
        team_host.owner_token(self.root)
        key = self.root / 'owner.key'
        for path, mode in ((self.root, 0o755), (key, 0o644)):
            original = path.stat().st_mode
            path.chmod(mode)
            with self.assertRaises(ValueError):
                team_host.owner_token(self.root)
            path.chmod(original)
