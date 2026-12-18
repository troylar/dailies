"""Refuse unsupported setup before any provider or output is used."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, vault
from dailies.tracker import Error


class ProtectedSetup(unittest.TestCase):
    def test_help_names_the_required_platform_before_setup(self):
        for command in (["policy", "keygen"], ["team-keygen"], ["team-notice-keygen"], ["vault-create"]):
            with self.subTest(command=command), redirect_stdout(io.StringIO()) as output:
                with self.assertRaises(SystemExit) as done:
                    cli.main([*command, "--help"])
                self.assertEqual(done.exception.code, 0)
                self.assertIn(
                    "macOS or Linux" if command == ["vault-create"] else "POSIX", output.getvalue()
                )

    def test_no_owner_checks(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            existing = root / "existing.key"
            existing.write_bytes(b"unchanged")
            with (
                patch.dict(os.environ, DAILIES_DB=str(root / "unused.db")),
                patch.object(os, "getuid", None, create=True),
                redirect_stdout(io.StringIO()) as output,
            ):
                for command in (["policy", "keygen"], ["team-keygen"], ["team-notice-keygen"]):
                    for target in (root / "missing.key", existing):
                        with self.subTest(command=command, file=target.name):
                            with self.assertRaisesRegex(Error, "POSIX"):
                                cli.main([*command, str(target), "--json"])
                            self.assertEqual(existing.read_bytes(), b"unchanged")
                            self.assertEqual(list(root.iterdir()), [existing])
                            self.assertEqual(output.getvalue(), "")

    def test_no_vault_backend(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with (
                patch.dict(os.environ, DAILIES_DB=str(root / "unused.db")),
                patch.object(vault.sys, "platform", "win32"),
                patch.object(vault, "backend") as keyring,
                redirect_stdout(io.StringIO()) as output,
            ):
                with self.assertRaisesRegex(Error, "macOS or Linux"):
                    cli.main(["vault-create", str(root / "new.vault")])
                self.assertEqual(list(root.iterdir()), [])
                self.assertEqual(output.getvalue(), "")
                keyring.assert_not_called()
