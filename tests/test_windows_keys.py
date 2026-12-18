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

    def test_fixed_inspection_script_and_separate_path(self):
        import base64
        from pathlib import Path
        from tempfile import TemporaryDirectory

        with (
            TemporaryDirectory() as folder,
            patch.dict(os.environ, SystemRoot=folder),
            patch.object(Path, "is_junction", return_value=False, create=True),
            patch.object(drill, "require_runner"),
            patch.object(drill.subprocess, "run") as run,
        ):
            path = Path(folder) / "spaces and [brackets]"
            path.mkdir()
            run.return_value.stdout = b'{"protected":true,"grants":[]}'
            with self.assertRaisesRegex(AssertionError, "Unexpected Windows access list"):
                drill.inspect_permissions(path, directory=True)
            argv = run.call_args.args[0]
            self.assertEqual(argv[-2], "-EncodedCommand")
            self.assertEqual(base64.b64decode(argv[-1]).decode("utf-16le"), drill._READ_ACL)
            self.assertEqual(run.call_args.kwargs["env"]["DAILIES_DRILL_FILE"], str(path))
            self.assertNotIn(str(path), drill._READ_ACL)
