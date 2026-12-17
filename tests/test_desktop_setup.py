import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from desktop_setup import FILES, enroll, restore
from config_loader import load_config


class InstallerTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.room = Path(tmp.name) / "room"
        self.path = self.room / FILES["claude"]
        self.path.parent.mkdir(parents=True)

    def test_restore_and_preserve(self):
        original = b'{"statusLine":{"command":"mine"}}\n'
        self.path.write_bytes(original)
        state = enroll(self.room)
        self.assertEqual(json.loads(self.path.read_text())["statusLine"]["command"], "mine")
        restore(self.room, state)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse((self.room / FILES["codex"]).exists())

    def test_conflict_rolls_back(self):
        self.path.write_text('{"hooks":{"PermissionRequest":[]}}')
        with self.assertRaises(ValueError):
            enroll(self.room)
        self.assertFalse((self.room / FILES["codex"]).exists())

    def test_new_room_and_later_edits(self):
        state = enroll(self.room)
        self.assertIn("statusline", json.loads(self.path.read_text())["statusLine"]["command"])
        self.path.write_text("{}")
        with self.assertRaises(ValueError):
            restore(self.room, state)
        self.assertEqual(self.path.read_text(), "{}")

    def test_cwd_is_opt_in(self):
        (self.room / "config.toml").write_text('[agents.codex]\ncommand="codex"\ncwd=".."')
        self.assertEqual(load_config(self.room)["agents"]["codex"]["cwd"], "..")
        (self.room / "data").mkdir()
        (self.room / "data/desktop-pairing.json").write_text("{}")
        self.assertEqual(load_config(self.room)["agents"]["codex"]["cwd"], str(self.room / "data/desktop-room"))


class OptInApprovalTests(TestCase):
    """In-app approvals are enabled only through enable(), after explicit consent."""

    def setUp(self):
        import desktop_setup
        self.ds = desktop_setup
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.saved = (desktop_setup.MARKER, desktop_setup.ROOM, desktop_setup.install_action)
        self.addCleanup(self._restore)
        desktop_setup.MARKER = root / "data/desktop-pairing.json"
        desktop_setup.ROOM = root / "data/desktop-room"

    def _restore(self):
        self.ds.MARKER, self.ds.ROOM, self.ds.install_action = self.saved

    def test_enable_writes_hooks_and_marker_once(self):
        self.ds.install_action = lambda: True
        self.assertTrue(self.ds.enable())
        state = json.loads(self.ds.MARKER.read_text())
        self.assertTrue(state["created_policy"])
        self.assertFalse(state["chat_access"])  # never widened by the setup window
        for relative in FILES.values():
            self.assertTrue((self.ds.ROOM / relative).is_file())
        self.assertFalse(self.ds.enable())  # second call is a no-op

    def test_cancelled_password_restores_hooks_and_writes_no_marker(self):
        def cancelled():
            raise SystemExit("Not authorized")
        self.ds.install_action = cancelled
        with self.assertRaises(SystemExit):
            self.ds.enable()
        self.assertFalse(self.ds.MARKER.exists())
        for relative in FILES.values():
            self.assertFalse((self.ds.ROOM / relative).exists())

    def test_available_requires_display_and_polkit(self):
        from unittest import mock
        with mock.patch.dict("os.environ", {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
            self.assertFalse(self.ds.available())
        with mock.patch("os.getuid", return_value=0), mock.patch.dict("os.environ", {"DISPLAY": ":0"}):
            self.assertFalse(self.ds.available())


class DedicatedRoomTests(TestCase):
    def _root(self, cwd='".."', fresh=True, marker=False):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "config.toml").write_text(
            '[server]\nport = 8300\ndata_dir = "./data"\n'
            f'[agents.claude]\ncommand = "claude"\ncwd = {cwd}\n'
            '[agents.codex]\ncommand = "codex"\ncwd = ".."\n')
        (root / "data").mkdir()
        if fresh:
            (root / "data/desktop-install.json").write_text('{"dedicated_room": true}')
        if marker:
            (root / "data/desktop-pairing.json").write_text('{"preserve_room": true}')
        return root

    def test_fresh_install_uses_dedicated_room(self):
        root = self._root()
        agents = load_config(root)["agents"]
        room = str((root / "data/desktop-room").resolve())
        self.assertEqual(agents["claude"]["cwd"], room)
        self.assertEqual(agents["codex"]["cwd"], room)

    def test_existing_install_keeps_its_paths(self):
        self.assertEqual(load_config(self._root(fresh=False))["agents"]["claude"]["cwd"], "..")

    def test_custom_cwd_is_preserved(self):
        self.assertEqual(load_config(self._root(cwd='"/srv/project"'))["agents"]["claude"]["cwd"], "/srv/project")

    def test_installer_marks_only_new_installs(self):
        import install_desktop
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        saved = install_desktop.ROOT
        self.addCleanup(setattr, install_desktop, "ROOT", saved)
        install_desktop.ROOT = Path(tmp.name)
        self.assertTrue(install_desktop.dedicated_room())
        self.assertTrue((Path(tmp.name) / "data/desktop-room").is_dir())
        self.assertFalse(install_desktop.dedicated_room())  # data exists now: never re-marked
