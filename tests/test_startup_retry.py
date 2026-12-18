import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from wingsdesk.desktop.deps import codex_extension_flags
from wingsdesk.agents import wrapper_unix as unix


class StartupTests(unittest.TestCase):
    def test_extension_capabilities(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "openai.chatgpt-26.1215" / "bin" / "linux" / "codex"
            shim = Path(tmp) / "codex"
            shim.write_text("#!/bin/bash\n# openai.chatgpt-*")
            flags = ["--no-daemon"]
            with patch.object(subprocess, "run", return_value=Mock(stdout=b"  --no-daemon\n")) as probe:
                self.assertEqual(codex_extension_flags(binary, []), flags)
                self.assertEqual(codex_extension_flags(shim, []), flags)
                self.assertEqual(codex_extension_flags(binary, flags), [])
                self.assertEqual(codex_extension_flags(Path(tmp)/"other", []), [])
                probe.return_value.stdout = b"old build"
                self.assertEqual(codex_extension_flags(binary, []), [])
                probe.side_effect = subprocess.TimeoutExpired("codex", 5)
                self.assertEqual(codex_extension_flags(binary, []), [])

    def test_two_fast_exits_stop(self):
        launches = []
        def tmux(argv, **kw):
            if argv[1] == "new-session":
                launches.append(argv[-1])
                self.assertLessEqual(len(launches), 2)
            return subprocess.CompletedProcess(argv, int(argv[1] == "has-session"), b"")
        with patch.object(unix, "_check_tmux"), patch.object(unix.subprocess, "run", tmux), \
                patch.object(unix.time, "sleep"), patch.object(unix.time, "monotonic", side_effect=[0,1,4,15]):
            unix.run_agent("codex", ["resume", "test"], ".", {}, None, "codex", False, Mock())
        self.assertEqual(len(launches), 2)
        self.assertIn("Launch failed", launches[1])
