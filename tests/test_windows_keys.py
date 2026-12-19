"""Test the Windows drill without touching a native credential store."""

import os
import unittest
from importlib.util import find_spec
from unittest.mock import Mock, patch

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
            patch.object(drill, "inspect_permissions") as inspect,
        ):
            drill.exercise()
        self.assertEqual(ring, {})
        self.assertEqual(
            [(call.args[0].name, call.kwargs) for call in inspect.call_args_list],
            [
                ("private", {"directory": True}),
                ("active-wal", {}),
                ("active-shm", {}),
                ("active", {}),
                ("backup", {}),
            ],
        )

    def test_private_root_and_inherited_files(self):
        for root, flags in ((True, 3), (False, 16)):
            grants = [[sid, 0, flags, 0x1F01FF] for sid in ("S-1-5-18", "S-1-5-32-544", "S-1-3-4")]
            drill.check_acl(root, root, grants)
            for invalid in (
                [],
                grants[:-1],
                grants + grants[:1],
                [*grants[:2], ["S-1-1-0", 0, flags, 0x1F01FF]],
                [*grants[:2], ["S-1-3-4", 1, flags, 0x1F01FF]],
                [*grants[:2], ["S-1-3-4", 0, 0, 0x1F01FF]],
                [*grants[:2], ["S-1-3-4", 0, flags, 1]],
            ):
                with self.assertRaises(AssertionError):
                    drill.check_acl(root, root, invalid)
            with self.assertRaises(AssertionError):
                drill.check_acl(root, not root, grants)

    def test_native_descriptor_and_owner_check(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        security = Mock(SE_FILE_OBJECT=1, OWNER_SECURITY_INFORMATION=1, DACL_SECURITY_INFORMATION=4)
        security.ConvertSidToStringSid.side_effect = str
        security.GetTokenInformation.return_value = ("runner", 0)
        descriptor = security.GetNamedSecurityInfo.return_value
        descriptor.GetSecurityDescriptorOwner.return_value = "runner"
        descriptor.GetSecurityDescriptorControl.return_value = (0x1000, 1)
        acl = descriptor.GetSecurityDescriptorDacl.return_value
        acl.GetAceCount.return_value = 3
        acl.GetAce.side_effect = lambda i: ((0, 3), 0x1F01FF, ("S-1-5-18", "S-1-5-32-544", "S-1-3-4")[i])
        modules = dict(win32api=Mock(), win32con=Mock(), win32security=security)
        with (
            TemporaryDirectory() as folder,
            patch.dict("sys.modules", modules),
            patch.object(Path, "is_junction", return_value=False, create=True),
            patch.object(drill, "require_runner"),
        ):
            path = Path(folder) / "spaces and [brackets]"
            path.mkdir()
            drill.inspect_permissions(path, directory=True)
            security.GetNamedSecurityInfo.assert_called_once_with(str(path), 1, 5)
            descriptor.GetSecurityDescriptorOwner.return_value = "other"
            with self.assertRaises(AssertionError):
                drill.inspect_permissions(path, directory=True)
            self.assertEqual(security.OpenProcessToken.return_value.Close.call_count, 2)
