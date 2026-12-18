"""No OS keyring or personal workspace access in these checks."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dailies import vault
from tests import test_folder_pilot as pilot
from tools import native_replacement as native


class NativeReplacement(unittest.TestCase):
    def test_local_refusal(self):
        with (
            patch.dict(os.environ, RUNNER_ENVIRONMENT="self-hosted"),
            patch.object(vault, "backend") as ring,
        ):
            with self.assertRaises(SystemExit):
                native.main()
            ring.assert_not_called()

    def test_interrupted_cleanup(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        ring = pilot.MemoryProvider()
        with self.assertRaises(InterruptedError), native.managed_keys(root, ring):
            for target in native.TARGETS:
                folder = root / target
                folder.mkdir(parents=True)
                name = os.urandom(16).hex()
                (folder / (name + ".staged")).touch()
                service = vault.SERVICE + (".backup" if vault.archive(folder) else "")
                ring.set_password(service, name, "synthetic")
            raise InterruptedError
        self.assertFalse(any(ring.services.values()))

    @unittest.skipUnless(pilot.find_spec("sqlcipher3"), "requires SQLCipher")
    def test_single_account_replacement(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        ring = pilot.MemoryProvider()
        case = pilot.FolderPilot("test_resume_on_replacement_recipient")
        with (
            patch.dict(os.environ, {"DAILIES_USER": "Sam"}, clear=True),
            patch.object(vault, "backend", return_value=ring),
            native.managed_keys(root, ring) as custody,
        ):
            case.exercise_replacement(root, pilot.invoke, custody)
        self.assertFalse(any(ring.services.values()))
