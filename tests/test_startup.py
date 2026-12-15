"""Keep assistant launches small without bypassing argument validation."""

import os
import subprocess
import sys
import unittest
from unittest.mock import patch

from dailies import cli, observations, startup
from dailies.providers import PHASES, PROVIDERS


class StartupTests(unittest.TestCase):
    def test_native_commands(self):
        for provider in [*PROVIDERS, "GHCP"]:
            for phase in PHASES:
                with (
                    patch.dict(os.environ, DAILIES_ORIGIN=""),
                    patch.object(sys, "argv", ["dailies", "observe", provider, phase]),
                    patch.object(observations, "receive", return_value=0) as receive,
                    self.assertRaises(SystemExit) as exit_status,
                ):
                    startup.entrypoint()
                self.assertEqual(exit_status.exception.code, 0)
                receive.assert_called_once_with("copilot" if provider == "GHCP" else provider, phase)

    def test_normal_parser_fallback(self):
        for args, origin in [
            ("", ""),
            ("show ABC --json", ""),
            ("observe --help", ""),
            ("observe codex invalid", ""),
            ("observe unknown after", ""),
            ("observe codex before --help", ""),
            ("observe codex before", "bad\nsource"),
        ]:
            with (
                patch.dict(os.environ, DAILIES_ORIGIN=origin),
                patch.object(sys, "argv", ["dailies", *args.split()]),
                patch.object(cli, "entrypoint") as entry,
            ):
                startup.entrypoint()
                entry.assert_called_once_with()

    def test_interrupted_callback(self):
        with (
            patch.dict(os.environ, DAILIES_ORIGIN=""),
            patch.object(sys, "argv", ["dailies", "observe", "claude", "after"]),
            patch.object(observations, "receive", side_effect=KeyboardInterrupt),
            self.assertRaises(SystemExit) as error,
        ):
            startup.entrypoint()
        self.assertEqual(error.exception.code, 130)

    def test_ignored_callback_in_fresh_process(self):
        program = """
import sys
from dailies.startup import entrypoint
try:
    entrypoint()
finally:
    assert 'dailies.cli' not in sys.modules
    assert 'dailies.storage' not in sys.modules
"""
        proc = subprocess.run(
            [sys.executable, "-c", program, "observe", "codex", "before"],
            env=dict(os.environ, DAILIES_ORIGIN="", DAILIES_SESSION=""),
            input=b"{}",
            capture_output=True,
            timeout=15,
        )
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, b"", b""))
