import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from wingsdesk.server import config as config_loader
from wingsdesk.desktop import first_run as setup


class FirstRun(unittest.TestCase):
    def test_cancel_then_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tool = root / 'codex'
            tool.touch(mode=0o700)
            with patch.object(setup.deps, 'TOOLS', root / '.tools'), patch.object(
                setup.deps, 'detect', return_value={'codex': None}
            ), patch.object(setup.deps, 'install', return_value=str(tool)) as install, patch.object(
                setup.deps, 'works', return_value=True
            ), patch.object(config_loader, 'ROOT', root), patch.dict(os.environ, PATH=os.defpath):
                self.assertFalse(setup.prepare(print, lambda names: False))
                install.assert_not_called()
                self.assertFalse(config_loader.desktop_tools())
                self.assertTrue(setup.prepare(print, lambda names: names == ['codex']))
                self.assertEqual(config_loader.desktop_tools(), {'codex': str(tool)})
                tool.unlink()
                self.assertFalse(config_loader.desktop_tools())


class ApprovalOfferTests(unittest.TestCase):
    def test_never_offered_unattended(self):
        from wingsdesk.desktop import first_run as desktop_first_run
        self.assertFalse(desktop_first_run.offer_approvals(no_launch=True))

    def test_offered_once_on_capable_desktop(self):
        from unittest import mock
        from wingsdesk.desktop import first_run as desktop_first_run
        from wingsdesk.approvals import setup as desktop_setup
        with mock.patch.object(desktop_setup, "available", return_value=True):
            with mock.patch.object(desktop_setup, "MARKER", Path("/nonexistent/marker")):
                self.assertTrue(desktop_first_run.offer_approvals())
            with mock.patch.object(desktop_setup, "MARKER", Path(__file__)):  # an existing file
                self.assertFalse(desktop_first_run.offer_approvals())
        with mock.patch.object(desktop_setup, "available", return_value=False):
            self.assertFalse(desktop_first_run.offer_approvals())
