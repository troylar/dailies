"""Offline checks for version comparison, cache behavior and explicit upgrades."""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from dailies import cli, updates
from dailies.storage import Store
from dailies.tracker import Error


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.db = self.root / "tracker.db"
        self.enterContext(
            patch.dict(os.environ, DAILIES_DB=str(self.db), DAILIES_SESSION="", DAILIES_FEATURE="")
        )
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.enterContext(patch.object(updates, "__version__", "1.2.0.dev5"))
        self.url = self.enterContext(patch.object(updates, "urlopen"))
        self.run = self.enterContext(patch("subprocess.run", return_value=Mock(returncode=0)))
        self.out = self.enterContext(redirect_stdout(io.StringIO()))

    def test_lookup(self):
        wheel = [{"packagetype": "bdist_wheel", "yanked": False}]
        releases = {
            "2.0.0rc1": wheel,
            "1.2.0": wheel,
            "1.10.0": wheel,
            "1.12.0": [{"packagetype": "bdist_wheel", "yanked": True}],
            "3.0.0": [{"packagetype": "sdist"}],
        }
        self.url.return_value = io.BytesIO(json.dumps({"releases": releases}).encode())
        self.assertEqual(updates.check(True)["latest"], "1.10.0")
        self.url.assert_called_once_with(updates.INDEX, timeout=5)
        self.url.side_effect = OSError
        self.assertEqual(updates.check(True)["status"], "available")
        with patch("time.time", return_value=updates.time.time() + updates.DAY):
            self.assertEqual(updates.check(True)["status"], "unavailable")
            self.assertEqual(updates.check(True)["status"], "unavailable")
        self.assertEqual(self.url.call_count, 2)
        self.assertEqual(cli.main(["update", "--json"]), 1)
        self.assertEqual(json.loads(self.out.getvalue())["status"], "unavailable")
        with self.assertRaisesRegex(Error, "PyPI"):
            cli.main(["update"])
        with patch.object(updates, "lookup", side_effect=OSError):
            self.assertEqual(updates.check()["status"], "unavailable")
        self.assertFalse(self.db.exists())

    def test_status_and_pin(self):
        with patch.object(updates, "latest_release", return_value="1.2.0"):
            cli.main(["update"])
            self.assertIn("--apply 1.2.0", self.out.getvalue())
            with self.assertRaisesRegex(Error, "newer"):
                cli.main(["update", "--apply", "1.2.1"])
            with (
                patch.dict(os.environ, DAILIES_SESSION="wrapped"),
                self.assertRaisesRegex(Error, "outside"),
            ):
                cli.main(["update", "--apply", "1.2.0"])
            with patch.object(updates, "__version__", "1.2.0"):
                cli.main(["update"])
                self.assertIn("latest stable release", self.out.getvalue())
            with patch.object(updates, "__version__", "1.3.0"):
                cli.main(["update"])
                self.assertIn("ahead", self.out.getvalue())
        self.run.assert_not_called()

    def test_installers(self):
        with patch.object(sys, "prefix", str(self.root)):
            with patch.object(sys, "base_prefix", sys.prefix), self.assertRaisesRegex(Error, "system"):
                updates.install_command("1.2.0")
            (self.root / "pipx_metadata.json").touch()
            with self.assertRaisesRegex(Error, "pipx"):
                updates.install_command("1.2.0")
            tool = self.root / "dailies-tracker"
            tool.mkdir()
            (tool / "uv-receipt.toml").touch()
            with patch.object(sys, "prefix", str(tool)):
                self.run.return_value.stdout = str(self.root)
                self.assertEqual(
                    updates.install_command("1.2.0"),
                    ["uv", "tool", "install", "--upgrade", "dailies-tracker==1.2.0"],
                )
                self.run.return_value.stdout = str(tool)
                with self.assertRaisesRegex(Error, "uv tool"):
                    updates.install_command("1.2.0")

    def test_apply(self):
        with (
            patch.object(sys, "prefix", str(self.root)),
            patch.object(updates, "latest_release", return_value="1.2.0"),
        ):
            self.run.return_value.returncode = 1
            with self.assertRaisesRegex(Error, "Update failed"):
                cli.main(["update", "--apply", "1.2.0"])
            self.assertFalse(self.db.exists())
            self.run.return_value.returncode = 0
            self.run.reset_mock()
            store = Store(self.db)
            store.write("E", "plan", "Riley", title="Example", project="Tools")
            store.db.close()
            cli.main(["update", "--apply", "1.2.0"])
            self.run.assert_called_once_with(
                [sys.executable, "-m", "pip", "install", "--upgrade", "dailies-tracker==1.2.0"]
            )
            (backup,) = self.root.glob("tracker.db.before-1.2.0-*.bak")
            restored = Store(backup, read_only=True)
            self.addCleanup(restored.db.close)
            self.assertEqual(restored.read("E").title, "Example")
