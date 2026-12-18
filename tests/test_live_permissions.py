import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import codex_live_permissions as codex
import desktop_compact as actions

MENU = """Update Model Permissions
  1. Ask for approval     Workspace
  2. Approve for me       Ask as needed
  3. Full Access          Use with caution
› 4. Read Only (current)  Read workspace
  enter select · esc back"""
WARNING = "Enable full access?\n1. Yes, continue anyway  Apply full access for this session\nenter select · esc back"


class LiveTests(unittest.TestCase):
    def test_mapping_and_changed_menu(self):
        for mode, number in zip(codex.MODES, "1234"):
            self.assertEqual(codex.selection(MENU, mode), number)
        self.assertEqual(codex.selection(MENU.replace("3.", "7."), "full"), "7")
        for other in (WARNING, MENU.replace("Read Only", "Other"), MENU.replace("3.", "2."),
                      MENU + "\n› draft", MENU.replace("Full Access", "Full Access denied")):
            self.assertIsNone(codex.selection(other, "full"))
        self.assertTrue(codex.menu_open(MENU))
        self.assertTrue(codex.menu_open(WARNING))
        self.assertFalse(codex.menu_open("› ready"))

    def test_full_warning_never_accepted(self):
        with patch("desktop_compact.send_slash", return_value="sent"), \
                patch("wrapper_unix._owned_pane", return_value="%7"), \
                patch("codex_live_permissions.time.sleep"), \
                patch("codex_live_permissions.subprocess.check_output", side_effect=[
                    b"codex 0 0", MENU.encode(), b"codex 0 0", MENU.encode(), b"codex 0 0", WARNING.encode()]), \
                patch("codex_live_permissions.subprocess.run") as run:
            self.assertEqual(codex.apply_mode(b"owner", "full"), "confirm")
            run.assert_called_once_with(["tmux", "send-keys", "-t", "%7", "-l", "3"], check=True, timeout=.75)

    def test_permissions_do_not_trigger_compaction(self):
        with tempfile.TemporaryDirectory() as d:
            ticket = Path(d) / "test.sessions"
            ticket.write_text("a"*32)
            callback = Mock(return_value="confirm")
            request = ticket.with_suffix(".permissions")
            for payload in ("b"*32 + ":" + "c"*32 + ":full", "a"*32 + ":" + "c"*32 + ":x;cmd"):
                request.write_text(payload)
                actions.consume(ticket, callback, permissions=True)
                callback.assert_not_called()
            request.write_text("a"*32 + ":" + "c"*32 + ":full")
            actions.consume(ticket, callback)
            callback.assert_not_called()
            actions.consume(ticket, callback, permissions=True)
            callback.assert_called_once_with("full")
            self.assertEqual(ticket.with_suffix("."+"c"*32).read_text(), "confirm")

    def test_unknown_action(self):
        self.assertEqual(codex.apply_mode(b"", "send-keys"), "unavailable")
        self.assertEqual(actions.send_slash(b"", "codex", "/exit"), "unavailable")
