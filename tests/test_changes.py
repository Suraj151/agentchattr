import asyncio
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from wingsdesk.server import app
from wingsdesk.server import changes


class ChangesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.root = self.repo / "project"
        self.root.mkdir()
        self.git("init", "-q")
        self.config = {"agents": {"codex": {"cwd": str(self.root)}}}
        self.instances = {"a": {"base": "codex"}, "b": {"base": "codex"}}

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=Test", "-c",
                                        "user.email=test@example.invalid", *args], cwd=self.repo)

    def read(self, path=None):
        return changes.collect(self.config, self.instances, "a", path)

    def test_nested_and_literal_paths(self):
        file = self.root / "[a]"
        file.write_text("before\n")
        (self.root / "a").write_text("private\n")
        (self.repo / "outside").write_text("outside\n")
        self.git("add", ".")
        self.assertIsNone(self.read()["head"])
        self.assertEqual(self.read()["files"][0]["status"], "added")
        self.git("commit", "-qm", "first")
        file.write_text("staged\n")
        self.git("add", ".")
        file.write_text("after\n")
        (self.root / "a").unlink()
        (self.repo / "outside").unlink()
        result = self.read()
        self.assertTrue(result["shared"])
        self.assertEqual(result["head"], self.git("rev-parse", "HEAD").decode()[:10])
        self.assertEqual([f["status"] for f in result["files"]], ["modified", "deleted"])
        self.assertEqual(result["files"][0]["additions"], 1)
        diff = self.read("[a]")["diff"]
        self.assertIn("+after", diff)
        self.assertNotIn("private", diff)
        for path in ("../outside", "*", "/etc/passwd", ".git/config"):
            with self.assertRaises(changes.ChangesError) as error:
                self.read(path)
            self.assertEqual(error.exception.status, 404)

    def test_untracked_and_binary(self):
        (self.root / "-new file").write_text("new\n")
        (self.root / "binary").write_bytes(b"a\0b")
        self.assertIn("+new", self.read("-new file")["diff"])
        self.assertTrue(self.read("binary")["binary"])
        with patch.object(changes, "DIFF_LIMIT", 12):
            result = self.read("-new file")
            self.assertTrue(result["truncated"])
            self.assertEqual(len(result["diff"]), 12)

    def test_preview_skips_folder_scan_and_ignored_files(self):
        (self.root / ".gitignore").write_text("secret\n")
        (self.root / "secret").write_text("private")
        (self.root / "dir").mkdir()
        file = self.root / "dir" / "file"
        file.write_text("before")
        self.git("add", ".")
        self.git("commit", "-qm", "first")
        file.write_text("after")
        with patch.object(changes, "_git", wraps=changes._git) as git:
            self.assertIn("+after", self.read("dir/file")["diff"])
            commands = [call.args[1:] for call in git.call_args_list]
            self.assertFalse(any("--numstat" in cmd or "ls-files" in cmd for cmd in commands))
            self.assertEqual(commands[-1][-2:], ("--", "dir/file"))
        for path in ("secret", ".gitignore", "dir", ".", "", "dir/../secret", "dir//file"):
            with self.assertRaises(changes.ChangesError) as error:
                self.read(path)
            self.assertEqual(error.exception.status, 404)

        file.unlink()
        file.parent.rmdir()
        self.assertIn("-before", self.read("dir/file")["diff"])
        with self.assertRaises(changes.ChangesError):
            self.read("dir")

    def test_git_status_and_staged_draft_without_writes(self):
        a = self.root / "test file.txt"
        a.write_text("staged")
        self.git("add", ".")
        a.write_text("changed after staging")
        before = (self.repo / ".git/index").read_bytes()
        status = changes.collect(self.config, self.instances, "a", status=True)
        self.assertEqual((status["staged"], status["unstaged"]), (1, 1))
        self.assertEqual(status["draft"], "Add test file.txt")
        self.assertEqual((self.repo / ".git/index").read_bytes(), before)
        self.git("commit", "-qm", "base")
        self.git("branch", "tracking")
        self.git("branch", "--set-upstream-to=tracking")
        self.git("commit", "-qam", "second")
        status = changes.collect(self.config, self.instances, "a", status=True)
        self.assertEqual((status["upstream"], status["ahead"], status["behind"]), ("tracking", 1, 0))
        self.assertFalse(status["draft"])

    def test_local_only(self):
        request = Mock(headers={"x-session-token": "test"})
        with patch.object(app, "session_token", "test"), patch.object(app, "config", self.config), \
                patch.object(app, "registry", Mock(get_all=lambda: self.instances)):
            for host, token, code in [("remote", "test", 403), ("127.0.0.1", "", 403),
                                      ("127.0.0.1", "test", 200)]:
                request.client.host = host
                request.headers["x-session-token"] = token
                response = asyncio.run(app.folder_changes(request, "a"))
                self.assertEqual(response.status_code, code)
                self.assertEqual(response.headers["cache-control"], "no-store")
