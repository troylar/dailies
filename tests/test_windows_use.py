"""Ordinary use on Windows, simulated on every system. The Windows CI job runs the real thing."""

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from dailies import assistants, hooks, integrations, live_tools, publishing, startup, withdrawals
from dailies.storage import Store
from dailies.tracker import Error


def stream(raw=b"", errors="strict", encoding="cp1252"):
    return io.TextIOWrapper(io.BytesIO(raw), encoding=encoding, errors=errors, newline="")


class WindowsUse(unittest.TestCase):
    def streams(self, *, platform="win32", raw=b"", **env):
        given = stream(raw), stream(), stream(errors="backslashreplace")
        with (
            patch.object(sys, "platform", platform),
            patch.dict(os.environ, dict(dict(PYTHONIOENCODING=""), **env)),
            patch.multiple(sys, stdin=given[0], stdout=given[1], stderr=given[2]),
        ):
            startup.use_utf8()
        return given

    def test_redirected_output_takes_every_character(self):
        text = "Manila 東京 ✓ café → done"
        source, out, err = self.streams(raw=text.encode())
        self.assertEqual(source.read(), text)
        for target in (out, err):
            target.write(text)
            target.flush()
            self.assertEqual(target.buffer.getvalue(), text.encode())
        self.assertEqual(err.errors, "backslashreplace")

    def test_bytes_that_are_not_utf8_do_not_stop_a_command(self):
        source, _, _ = self.streams(raw=b"caf\xe9")
        self.assertEqual(source.read(), "caf\ufffd")

    def test_other_systems_and_a_chosen_encoding_stay(self):
        for options in (dict(platform="linux"), dict(PYTHONIOENCODING="cp1252")):
            with self.subTest(options=options):
                self.assertEqual([item.encoding for item in self.streams(**options)], ["cp1252"] * 3)

    def test_a_terminal_or_no_streams_stay(self):
        terminal = stream(encoding="utf-8", errors="surrogateescape")
        with (
            patch.object(sys, "platform", "win32"),
            patch.dict(os.environ, PYTHONIOENCODING=""),
            patch.multiple(sys, stdin=None, stdout=terminal, stderr=None),
        ):
            startup.use_utf8()
        self.assertEqual(terminal.errors, "surrogateescape")

    def test_a_file_that_is_open_elsewhere_is_replaced_when_it_closes(self):
        busy = PermissionError("in use")
        with patch.object(publishing.time, "sleep"), patch.object(publishing.os, "replace") as move:
            with patch.object(publishing.sys, "platform", "win32"):
                move.side_effect = [busy, busy, None]
                publishing.replace("new", "old")
                self.assertEqual(move.call_count, 3)
                move.side_effect = busy
                with patch.object(publishing, "REPLACE_WAIT", 0), self.assertRaises(PermissionError):
                    publishing.replace("new", "old")
            with patch.object(publishing.sys, "platform", "linux"), self.assertRaises(PermissionError):
                publishing.replace("new", "old")

    def test_snapshots_keep_their_line_ends(self):
        with tempfile.TemporaryDirectory() as folder:
            publishing.write_snapshot(Path(folder, "skill.md"), "one\ntwo\n")
            self.assertEqual(Path(folder, "skill.md").read_bytes(), b"one\ntwo\n")

    def test_command_files_start_by_their_full_path(self):
        argv = ["npm", "test"]
        with patch.object(hooks.sys, "platform", "linux"):
            self.assertEqual(hooks.command(argv), argv)
        with patch.object(hooks.sys, "platform", "win32"):
            with patch.object(hooks.shutil, "which", return_value="C:\\node\\npm.CMD"):
                self.assertEqual(hooks.command(argv), ["C:\\node\\npm.CMD", "test"])
            with patch.object(hooks.shutil, "which", return_value=None):
                self.assertEqual(hooks.command(argv), argv)

    def test_withdrawal_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            os.chmod(folder, 0o755)
            with patch.object(withdrawals.sys, "platform", "linux"):
                self.assertFalse(withdrawals.is_private(Path(folder)))
            with patch.object(withdrawals.sys, "platform", "win32"):
                self.assertTrue(withdrawals.is_private(Path(folder)))

    def test_shared_receipts_are_refused_elsewhere(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            closing(Store(":memory:").db) as db,
            patch.object(withdrawals, "directory", return_value=Path(folder)),
            patch.object(withdrawals, "is_private", return_value=False),
            self.assertRaisesRegex(Error, "private receipt store"),
        ):
            withdrawals.receipt(db, 1, "0" * 32)

    def test_git_names_are_utf8(self):
        with patch.object(live_tools.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "東京\n")
            self.assertEqual(live_tools.git(".", "branch"), "東京")
        self.assertEqual(run.call_args.kwargs["encoding"], "utf-8")

    def test_preview_files_stay_upgradeable(self):
        for versions in (assistants.SKILL_VERSIONS, integrations.PLUGIN_VERSIONS):
            self.assertLessEqual({f"0.7.0.dev{number}" for number in (1, 2, 3)}, set(versions.values()))
