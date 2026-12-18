"""Renaming the app must not switch off approvals that are already set up."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wingsdesk.approvals import setup


class PolicyRename(unittest.TestCase):
    def test_previous_release_is_recognised_exactly(self):
        now = setup.POLICY.read_bytes()
        old = now.replace(b"WingsDesk", b"AgentChattr")
        self.assertTrue(setup._known(now))
        self.assertTrue(setup._known(old))

    def test_any_other_change_is_rejected(self):
        old = setup.POLICY.read_bytes().replace(b"WingsDesk", b"AgentChattr")
        for bad in (old.replace(b"auth_admin", b"yes"), old.replace(b">no<", b">yes<"), old + b" ", b""):
            self.assertNotIn(bad, (old,))
            self.assertFalse(setup._known(bad))


if __name__ == "__main__":
    unittest.main()
