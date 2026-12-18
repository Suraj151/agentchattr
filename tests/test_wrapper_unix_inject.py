"""Exercise real child-process timeouts without hanging a real tmux server."""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

from wingsdesk.agents import wrapper_unix


@unittest.skipIf(sys.platform == 'win32', 'Unix executable fixture')
class InjectTimeoutTests(unittest.TestCase):
    def test_stuck_delivery_and_cleanup_return_without_retyping(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            calls = root / 'calls'
            executable = root / 'tmux'
            executable.write_text(
                '#!' + sys.executable + '\n'
                'import os, sys, time\n'
                'verb = sys.argv[1]\n'
                'with open(os.environ["TEST_TMUX_CALLS"], "a") as f: f.write(verb + "\\n")\n'
                'if verb == os.environ["TEST_TMUX_STALL"]: time.sleep(30)\n'
                'if verb == "display-message": print("%7")\n'
                'if verb == "paste-buffer" and os.environ["TEST_TMUX_STALL"] == "delete-buffer": sys.exit(1)\n'
            )
            executable.chmod(0o755)
            for stalled in ['display-message', 'load-buffer', 'paste-buffer', 'send-keys', 'delete-buffer']:
                with self.subTest(stalled=stalled):
                    calls.write_text('')
                    env = {'PATH': str(root) + os.pathsep + os.environ.get('PATH', ''),
                           'TEST_TMUX_CALLS': str(calls), 'TEST_TMUX_STALL': stalled}
                    with mock.patch.dict(os.environ, env), mock.patch.object(wrapper_unix, 'TMUX_COMMAND_TIMEOUT', .2):
                        start = time.monotonic()
                        ok = wrapper_unix.inject('short test', tmux_session='test', delay=0)
                        elapsed = time.monotonic() - start
                    verbs = calls.read_text().splitlines()
                    self.assertIs(ok, False)
                    self.assertLess(elapsed, 3, 'a child-process hang must be bounded')
                    self.assertLessEqual(verbs.count('paste-buffer'), 1, 'do not retry a possibly delivered paste')
                    self.assertLessEqual(verbs.count('send-keys'), 1, 'do not repeat Enter')
                    if stalled != 'send-keys':
                        self.assertNotIn('send-keys', verbs, 'no Enter after an earlier failure')


class ClaudeMenuTests(unittest.TestCase):
    owner = b"123 $4 %8 901"
    ready = "❯ "
    menu = "Pick an option\n❯ 1. Choice\nEnter to confirm · Esc to cancel"
    approval = "Do you want to proceed?\n❯ 1. Yes\n  2. No"

    def simulate(self, screens, stop=None):
        events = []
        pending = iter(screens)

        def tmux(argv, **kwargs):
            verb = argv[1]
            if verb == "capture-pane":
                screen = next(pending)
                events.append(screen)
                return wrapper_unix.subprocess.CompletedProcess(argv, 0, screen.encode())
            events.append(verb)
            return wrapper_unix.subprocess.CompletedProcess(argv, 0, b"")

        def guard():
            return wrapper_unix._wait_for_claude_input(self.owner, stop)

        with mock.patch.object(wrapper_unix, "_owned_pane", return_value="%8"), \
                mock.patch.object(wrapper_unix.subprocess, "run", side_effect=tmux), \
                mock.patch.object(wrapper_unix.time, "sleep"):
            ok = wrapper_unix.inject("mention", tmux_session="room", identity=self.owner,
                                     wait_for_input=guard)
        return ok, events

    def test_permission_before_paste_and_confirmation_before_enter(self):
        ok, events = self.simulate([self.approval, self.ready, self.menu, self.menu, self.ready])
        self.assertTrue(ok)
        self.assertEqual(events, ["load-buffer", self.approval, self.ready, "paste-buffer",
                                  self.menu, self.menu, self.ready, "send-keys"])

    def test_account_prompt_before_paste(self):
        with mock.patch("wingsdesk.approvals.requests.parse_prompt", side_effect=["account", None, None]):
            ok, events = self.simulate(["account", self.ready, self.ready])
        self.assertTrue(ok)
        self.assertEqual(events[:4], ["load-buffer", "account", self.ready, "paste-buffer"])

    def test_stop_while_menu_open_after_paste_never_confirms(self):
        stop = mock.Mock(side_effect=[False, False, False, True])
        ok, events = self.simulate([self.ready, self.menu], stop)
        self.assertFalse(ok)
        self.assertEqual(events, ["load-buffer", self.ready, "paste-buffer", self.menu])

    def test_empty_capture_does_not_submit(self):
        ok, events = self.simulate([self.ready, ""])
        self.assertFalse(ok)
        self.assertNotIn("send-keys", events)
