"""Offline two-folder pilot with real SQLCipher and disposable, simulated key custody."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import chdir, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from dailies import cli, vault
from dailies.tracker import Error
from tools import installed_progress as progress


class MemoryProvider:
    """One simulated machine. Only the optional archive service can span machines."""

    def __init__(self, archives: dict[str, str] | None = None):
        self.services = {vault.SERVICE: {}, vault.SERVICE + ".backup": {} if archives is None else archives}

    def get_password(self, service: str, name: str) -> str | None:
        return self.services[service].get(name)

    def set_password(self, service: str, name: str, value: str) -> None:
        self.services[service][name] = value

    def delete_password(self, service: str, name: str) -> None:
        del self.services[service][name]


def invoke(workspace: Path, *args: str) -> str:
    """Match installed_progress.invoke's interface without invoking live hooks or the OS keyring."""
    home = str(workspace.parent)
    with (
        patch.dict(
            os.environ, HOME=home, USERPROFILE=home, DAILIES_DB=str(workspace), DAILIES_UPDATE_CHECK="0"
        ),
        redirect_stdout(io.StringIO()) as output,
    ):
        try:
            code = cli.main(list(args))
        except Error as exc:
            raise subprocess.CalledProcessError(
                1, args[0], output=output.getvalue(), stderr=str(exc)
            ) from exc
        if code:
            raise AssertionError(f"{args[0]} returned {code}")
        return output.getvalue()


@unittest.skipUnless(find_spec("sqlcipher3"), "Install the SQLCipher test provider on CPython 3.13")
class FolderPilot(unittest.TestCase):
    def test_handoff_and_replacement(self):
        self.assertTrue(__debug__, "The exchange fixture needs Python assertions enabled")
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(chdir(root))
        self.enterContext(patch.dict(os.environ, {"DAILIES_USER": "Sam"}, clear=True))
        sender, reader = root / "sender", root / "reader"
        sender.mkdir(mode=0o700)
        reader.mkdir(mode=0o700)
        archives = {}
        workspace = reader / "local.vault"
        with patch.object(vault, "backend", return_value=MemoryProvider(archives)):
            invoke(workspace, "vault-create", str(workspace))
            public = json.loads(invoke(workspace, "team-keygen", str(reader / "reader.key"), "--json"))[
                "public_key"
            ]
            with patch.object(vault, "backend", return_value=MemoryProvider()):
                progress.publish(sender, sender / "sender.db", public, invoke)
                progress.publish_plan(sender, invoke, folder_only=True)

            # Only fixed synthetic batches, grant files and expected results cross the boundary.
            inbox = reader / "inbox"
            inbox.mkdir()
            for name in progress.VECTOR_FILES + progress.PLAN_FILES:
                shutil.copyfile(sender / "vector" / name, inbox / name)
            self.assertFalse((sender / "reader.key").exists())
            self.assertFalse((reader / "publisher.key").exists())
            unchanged = progress.verify(reader, workspace, inbox, invoke, sys.platform, plans=True)
            progress.verify_plan(reader, workspace, inbox, invoke, sys.platform, unchanged)
            checkpoint = json.loads(invoke(workspace, "grant-checkpoint", "--json"))["checkpoint"]
            backup = reader / "latest.backup.vault"
            identity = json.loads(invoke(workspace, "backup", str(backup), "--json"))["backup_id"]

        replacement = root / "replacement"
        replacement.mkdir(mode=0o700)
        saved = replacement / "copy.backup.vault"
        shutil.copytree(backup, saved)
        fresh = replacement / "restored.vault"
        restore = (
            "restore",
            str(saved),
            "--backup-id",
            identity,
            "--grant-checkpoint",
            checkpoint,
            "--json",
        )
        with patch.object(vault, "backend", return_value=MemoryProvider()):
            for target, command in ((workspace, ("show", "APP-1", "--json")), (fresh, restore)):
                with self.assertRaises(subprocess.CalledProcessError) as refused:
                    invoke(target, *command)
                self.assertFalse(refused.exception.stdout)
                self.assertIn(
                    "locked" if target == workspace else "Encrypted copy failed", refused.exception.stderr
                )
                self.assertFalse(fresh.exists())

        # Remove the original synthetic files before trying with independent archive custody.
        shutil.rmtree(sender)
        shutil.rmtree(reader)
        with patch.object(vault, "backend", return_value=MemoryProvider(archives)):
            self.assertEqual(json.loads(invoke(fresh, *restore))["backup_id"], identity)
            self.assertEqual(
                json.loads(invoke(fresh, "grant-checkpoint", "--json"))["checkpoint"], checkpoint
            )
            self.assertEqual(
                json.loads(invoke(fresh, "show", "APP-1", "--json"))["title"], "Receiver owns this"
            )
            self.assertEqual(
                json.loads(invoke(fresh, "sharing", "status", "--json"))["publication"], "disabled"
            )
