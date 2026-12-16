"""Keep snapshot commands independent of Unix terminal and locking modules."""

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from dailies import cli, seen
from dailies.tracker import Error


class PlatformTest(unittest.TestCase):
    def test_windows_snapshot_and_service_boundary(self):
        with (
            patch.object(sys, "platform", "win32"),
            patch.dict(sys.modules, dict.fromkeys(["tty", "termios", "fcntl"])),
            patch.object(sys.stdin, "isatty", return_value=True),
            redirect_stdout(io.StringIO()) as output,
            patch.object(output, "isatty", return_value=True),
        ):
            cli.main(["milestones", "watch", "--demo"])
            cli.main(["demo"])
            self.assertIn("Profile ready", output.getvalue())
            self.assertIn("GH-52", output.getvalue())
            with self.assertRaisesRegex(Error, "require macOS or Linux"):
                cli.main(["web", "status"])

    def test_windows_lock_closes_on_failure(self):
        api = Mock()
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(sys, "platform", "win32"),
            patch.dict(sys.modules, msvcrt=api),
        ):
            root = Path(folder)
            api.locking.side_effect = PermissionError("busy")
            with self.assertRaises(PermissionError), seen.locked_folder(root):
                self.fail("entered without a lock")
            api.locking.side_effect = None
            with seen.locked_folder(root):
                self.assertEqual(api.locking.call_args.args[1:], (api.LK_LOCK, 1))
            (root / ".lock").unlink()
