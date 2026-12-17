import os
import unittest
from unittest.mock import patch

import desktop_agents as da


class NativeLaunchTests(unittest.TestCase):
    def test_reject_unknown_provider(self):
        for value in ("", "codex --help", "arbitrary"):
            with self.assertRaises(ValueError):
                da.terminal(value)

    @patch.object(da, "load_config", return_value={"agents": {"codex": {"command": "codex"}}})
    def test_changed_room(self, _):
        with self.assertRaisesRegex(ValueError, "Room settings"):
            da.plan("codex", da.ROOT / "data", "http://127.0.0.1:17777/")

    @patch.object(da, "load_config", return_value={"agents": {"claude": {"command": "not-claude"}}})
    def test_custom_command_refused(self, _):
        with self.assertRaisesRegex(ValueError, "entry"):
            da.plan("claude", da.ROOT / "data", "http://127.0.0.1:8300/")

    @unittest.skipIf(os.name == "nt", "Unix terminals")
    @patch.object(da.shutil, "which", return_value="/bin/fake")
    @patch.dict(os.environ, {"AGENTCHATTR_DATA_DIR": "/room with spaces", "AGENTCHATTR_PORT": "18300"})
    def test_argument_boundaries(self, _):
        with patch.object(da.sys, "platform", "linux"):
            args, flags = da.terminal("codex")
            self.assertEqual(args[:2], ["gnome-terminal", "--"])
            self.assertIn("/room with spaces", args)
            self.assertIn("18300", args)
            self.assertEqual(flags, 0)
        with patch.object(da.sys, "platform", "darwin"):
            args, _ = da.terminal("claude")
            self.assertNotIn("/room with spaces", args[2])
            self.assertIn("'/room with spaces'", args[3])

    @unittest.skipIf(os.name == "nt", "Unix terminals")
    @patch.object(da.shutil, "which", return_value=None)
    def test_missing_tmux(self, _):
        with self.assertRaisesRegex(ValueError, "tmux"):
            da.terminal("claude")
