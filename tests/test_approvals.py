import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from approvals import parse_prompt, pending
from overview import save, launch_args, selected


class ApprovalTests(unittest.TestCase):
    def test_menu(self):
        pane = ("Would you like to run the following command?\n"
                "  Reason: May I run the integration tests?\n"
                "  $ hidden-command password=1234\n"
                "› 1. Yes, proceed (y)\n  2. No, and tell Codex what to do differently (esc)")
        self.assertEqual(parse_prompt("codex", pane), "May I run the integration tests?")
        self.assertIsNone(parse_prompt("codex", pane.split("›")[0]))
        self.assertNotIn("password", parse_prompt("codex", pane.replace("integration", "password")))
        self.assertIsNone(parse_prompt("codex", "ordinary output"))
        self.assertIsNone(parse_prompt("claude", pane))

    def test_wrapped_prompt(self):
        prompt = "Would you like to run the following command?\nReason: May I save the\n    dashboard changes?\n  $ private-command\n1. Yes, proceed\n2. No, cancel"
        self.assertEqual(parse_prompt("codex", prompt), "May I save the dashboard changes?")

    def test_claude(self):
        pane = "Do you want to proceed?\n ❯ 1. Yes\n  2. No"
        self.assertIn("Claude", parse_prompt("claude", pane))
        self.assertIsNone(parse_prompt("claude", "Do you want to proceed?"))

    def test_only_current_menu_counts(self):
        codex = ("Would you like to run the following command?\nReason: Run tests?\n"
                 "› 1. Yes, proceed\n  3. No, cancel\nPress enter to confirm or esc to cancel")
        claude = "Do you want to proceed?\n1. Yes\n2. No\nEsc to cancel"
        for provider, pane in (("codex", codex), ("claude", claude)):
            self.assertTrue(parse_prompt(provider, pane))
            self.assertIsNone(parse_prompt(provider, pane + "\nRunning tests"))
            self.assertIsNone(parse_prompt(provider, pane + "\n" + pane.splitlines()[0]))
        self.assertEqual(parse_prompt("codex", codex + "\n" + codex.replace("Run", "Repeat")),
                         "Repeat tests?")

    def test_missing_tmux(self):
        with patch("approvals.subprocess.run", side_effect=OSError):
            self.assertIsNone(pending(".", "codex", "codex"))

    def test_preset(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(selected(d, "codex"), "default")
            with self.assertRaises(ValueError):
                save(d, "codex", "danger-full-access")
            save(d, "codex", "read-only")
            self.assertEqual(launch_args(d, "codex", []), ["--sandbox", "read-only", "--ask-for-approval", "on-request"])
            with self.assertRaises(ValueError):
                launch_args(d, "codex", ["-s", "workspace-write"])
            save(d, "claude", "plan")
            self.assertEqual(launch_args(d, "claude", []), ["--permission-mode", "plan"])

    def test_unique_numbered_terminal(self):
        from subprocess import CompletedProcess
        with tempfile.TemporaryDirectory() as d, patch("approvals.subprocess.run") as run:
            Path(d, "tmux-codex").mkdir()
            menu = b"Would you like to run the following command?\n1. Yes, proceed\n2. No, cancel"
            for sessions, target in [(b"agentchattr-codex-2", "codex-2"),
                                     (b"agentchattr-codex-1\nagentchattr-codex-2", "codex")]:
                run.side_effect = [CompletedProcess([], 0, sessions), CompletedProcess([], 0, menu)]
                self.assertTrue(pending(d, "codex", "codex", single=True))
                self.assertEqual(run.call_args.args[0][-1], "=agentchattr-" + target + ":")
