import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import launch_settings as ls


class LaunchTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.folder = Path(td.name)
        env = patch.dict(os.environ, CODEX_HOME=td.name)
        env.start()
        self.addCleanup(env.stop)
        (self.folder/"models_cache.json").write_text(json.dumps({"models":[
            {"slug":"model-one","visibility":"list"}, {"slug":"hidden","visibility":"hide"}]}))
        self.cfg = {"agents":{"codex":{"command":"codex"}},"server":{"data_dir":td.name}}
        self.instances = {"codex":{"base":"codex"}}
        self.request = {"name":"codex","preset":"locked","model":"model-one"}

    def submit(self):
        return ls.propose(self.cfg, self.instances, self.request)

    def test_only_paired_allow_persists(self):
        for answer in (None, {"decision":"deny"}, {"decision":"defer"}):
            with patch.object(ls,"ask_panel",return_value=answer):
                self.assertNotEqual(self.submit(), "saved")
                self.assertFalse(ls.path_for(self.folder,"codex").exists())
        with patch.object(ls,"ask_panel",return_value={"decision":"allow"}):
            self.assertEqual(self.submit(), "saved")
        args = ["--model","old","--sandbox","read-only","--no-restart"]
        self.assertEqual(ls.launch_args(self.folder,"codex",args),
            ["--no-restart","--model","model-one","--sandbox","read-only","--ask-for-approval","never"])

    def test_model_allowlist(self):
        with patch.object(ls,"ask_panel") as panel:
            for v in ("hidden","--foo","x ; cmd"):
                self.request["model"] = v
                self.assertEqual(self.submit(),"invalid")
            panel.assert_not_called()

    def test_claude_mcp_preserved(self):
        flags = ["--no-restart","--strict-mcp-config","--allowedTools","a","b"]
        ls.save(self.folder,"claude","plan","sonnet")
        self.assertEqual(ls.launch_args(self.folder,"claude",flags),
                         flags+["--model","sonnet","--permission-mode","plan"])
        ls.save(self.folder,"claude","default","default")
        self.assertEqual(ls.launch_args(self.folder,"claude",flags),flags)

    def test_exact_launch_policies(self):
        for mode in ("auto", "plan", "acceptEdits"):
            ls.save(self.folder, "claude", mode)
            self.assertEqual(ls.launch_args(self.folder, "claude", ["--permission-mode=default"]),
                             ["--permission-mode", mode])
        for mode, policy in (("read-only", "on-request"), ("locked", "never")):
            ls.save(self.folder, "codex", mode)
            argv = ls.launch_args(self.folder, "codex", ["-s","read-only","-a","never"])
            self.assertEqual(argv, ["--sandbox","read-only","--ask-for-approval",policy])
            self.assertEqual(ls.launch_args(self.folder, "codex", argv), argv)

    def test_room_chat_is_explicit_and_scoped(self):
        marker = self.folder / 'desktop-pairing.json'
        room = self.folder / 'desktop-room'
        room.mkdir()
        for cli in ('claude', 'codex'):
            marker.write_text('{}')
            self.assertEqual(ls.room_chat_args(self.folder, room, cli), [])
            marker.write_text('{"chat_access":true}')
            self.assertEqual(ls.room_chat_args(self.folder, room.parent, cli), [])
            args = ls.room_chat_args(self.folder, room, cli)
            names = ('chat_read','chat_send','chat_claim','chat_who','chat_channels','chat_join')
            if cli == 'codex':
                self.assertEqual(args, [arg for t in names for arg in
                    ('-c', f'mcp_servers.agentchattr.tools.{t}.approval_mode="approve"')])
            else:
                self.assertEqual(args, ['--allowedTools', *('mcp__agentchattr__'+t for t in names)])
