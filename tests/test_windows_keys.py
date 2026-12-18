"""Test the Windows drill without touching a native credential store."""

import os
import unittest
from importlib.util import find_spec
from unittest.mock import patch

from tools import windows_keys as drill


class MemoryRing(dict):
    def get_password(self, service, account):
        return self.get((service, account))

    def set_password(self, service, account, value):
        if (service, account) in self:
            raise AssertionError("Delete before replacement")
        self[service, account] = value

    def delete_password(self, service, account):
        del self[service, account]


class WindowsKeys(unittest.TestCase):
    def test_self_hosted_denied(self):
        with patch.dict(os.environ, RUNNER_ENVIRONMENT="self-hosted"), self.assertRaises(SystemExit):
            drill.require_runner()

    @unittest.skipUnless(find_spec("sqlcipher3"), "requires SQLCipher")
    def test_independent_export_and_cleanup(self):
        ring = MemoryRing()
        with (
            patch.object(drill, "backend", return_value=ring),
            patch.object(drill, "child", drill.probe),
            patch.object(drill, "require_runner"),
        ):
            drill.exercise()
        self.assertEqual(ring, {})
