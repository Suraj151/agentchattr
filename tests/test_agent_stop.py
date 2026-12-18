import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import desktop_agents as agents


class StopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tokens = {"codex-1": "a"*32, "codex-2": "b"*32}
        self.controls = {n: agents.StopControl(self.root, lambda t=t: t) for n,t in self.tokens.items()}
        self.save()
        for control in self.controls.values():
            self.assertFalse(control.requested())
            self.addCleanup(control.close)

    def save(self):
        rows = {n: dict(name=n, token=t) for n,t in self.tokens.items()}
        (self.root/"registry.json").write_text(json.dumps({"instances":rows}))
        return True

    def test_only_confirmed_target(self):
        for confirmed in (False, True):
            self.assertFalse(agents.request_stop(self.root, "codex-2", "b"*32, lambda: confirmed))
            self.assertEqual(self.controls["codex-2"].requested(), confirmed)
            self.assertFalse(self.controls["codex-1"].requested())

    def test_stale_or_replaced(self):
        ask = Mock()
        self.assertTrue(agents.request_stop(self.root, "codex-2", "a"*32, ask))
        ask.assert_not_called()
        self.tokens["codex-2"] = "c"*32
        self.assertTrue(agents.request_stop(self.root, "codex-2", "b"*32, self.save))
        self.assertFalse(self.controls["codex-2"].requested())

    def test_no_control_on_legacy_wrapper(self):
        self.controls["codex-1"].close()
        ask = Mock()
        self.assertTrue(agents.request_stop(self.root, "codex-1", "a"*32, ask))
        ask.assert_not_called()

    @unittest.skipUnless(__import__('os').environ.get('AGENTCHATTR_TEST_APP') == '1', 'Qt opt-in')
    def test_menu_and_top_bar_use_same_confirmation(self):
        from qtpy import QtCore, QtWidgets
        from types import SimpleNamespace
        from desktop_ui import DesktopApi
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        menu = QtWidgets.QMenu()
        url = 'http://127.0.0.1:8300'
        ui = SimpleNamespace(data_dir=self.root, server_url=url,
                             window=SimpleNamespace(native=None, get_current_url=lambda: url))
        agents.add_stop_menu(menu, ui)
        action = menu.actions()[0]
        submenu = action.menu()
        submenu.aboutToShow.emit()
        self.assertEqual(len(submenu.actions()), 2)
        seen = []
        def choose():
            dialog = app.activeModalWidget()
            seen.append(dialog.text())
            button = dialog.defaultButton() if len(seen) == 1 else next(
                b for b in dialog.buttons() if b.text() == 'Stop agent')
            button.click()
        QtCore.QTimer.singleShot(30, choose)
        submenu.actions()[1].trigger()
        self.assertFalse(self.controls["codex-2"].requested())
        QtCore.QTimer.singleShot(30, choose)
        self.assertTrue(DesktopApi(ui).request_stop("codex-2"))
        self.assertEqual(seen, ["Stop @codex-2?"] * 2)
        self.assertTrue(self.controls["codex-2"].requested())
        self.assertFalse(self.controls["codex-1"].requested())
