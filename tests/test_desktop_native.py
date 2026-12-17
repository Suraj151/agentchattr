"""Native UI regression tests with no live actions."""
import os
import time
import unittest
from unittest.mock import patch

@unittest.skipUnless(os.environ.get("AGENTCHATTR_TEST_APP") == "1", "Qt opt-in")
class Native(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6 import QtWidgets, QtCore, QtWebEngineWidgets
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.widgets, cls.core = QtWidgets, QtCore

    def click(self, name):
        def act():
            box = self.app.activeModalWidget()
            self.labels = [b.text() for b in box.findChildren(self.widgets.QPushButton)]
            for b in box.findChildren(self.widgets.QPushButton):
                if b.text() == name:
                    b.click()
                    return
            box.reject()
        self.core.QTimer.singleShot(30, act)

    def test_full_review(self):
        from desktop_review import review
        data = dict(provider="codex", tool="Mock", detail="inert test data", deadline=time.monotonic()+10)
        for label, expected in [("Deny","deny"),("Use terminal","defer"),("Allow once","allow"),("Close","deny")]:
            self.click(label)
            self.assertEqual(review(data),expected)

    def test_private_layout(self):
        import json
        from desktop_review import review
        command = "echo '<b>literal</b>'\nprintf done"
        detail = json.dumps({"cwd": "/sample", "tool_input": {"command": command, "timeout": 30}})
        observed = []
        def inspect():
            dialog = self.app.activeModalWidget()
            try:
                body = dialog.findChild(self.widgets.QPlainTextEdit)
                observed.append((body.isReadOnly(), body.toPlainText()))
                for toggle in dialog.findChildren(self.widgets.QCheckBox):
                    if toggle.text() == "Original JSON":
                        toggle.click()
                        observed.append(body.toPlainText())
                observed.append(any(b.isDefault() for b in dialog.findChildren(self.widgets.QPushButton)))
            finally:
                dialog.reject()
        self.core.QTimer.singleShot(40, inspect)
        data = dict(provider="codex", tool="Bash", detail=detail, deadline=time.monotonic()+5)
        self.assertEqual(review(data), "deny")
        self.assertTrue(observed[0][0])
        for text in ("Working folder\n/sample", "Command\n" + command, '"timeout": 30'):
            self.assertIn(text, observed[0][1])
        self.assertEqual(observed[1:], [detail, False])
        data["deadline"] = time.monotonic()-1
        self.assertEqual(review(data), "deny")

    def test_conflict_choices(self):
        from desktop_rooms import Conflict, choose
        for label, value in [("Use Running Room","reuse"),("Start Separately","separate"),("Retry","retry"),("Cancel",None)]:
            self.click(label)
            self.assertEqual(choose(Conflict("Synthetic room", "tag")), value)
        self.click("Cancel")
        self.assertIsNone(choose(Conflict("Unknown server")))
        self.assertNotIn("Use Running Room", self.labels)
