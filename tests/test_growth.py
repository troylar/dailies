"""Isolated daily file allocation observations. No workspace events."""

import io
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dailies import cli, growth, space, web
from dailies.tracker import Error


class Growth(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "private-name.db"
        self.path.write_bytes(b"synthetic")
        self.enterContext(patch.dict(os.environ, HOME=str(self.root), DAILIES_DB=str(self.path)))
        self.file = growth.location(self.path)
        self.day = self.enterContext(patch("dailies.growth.today", return_value=740000))
        self.free = self.enterContext(
            patch("dailies.space.shutil.disk_usage", return_value=SimpleNamespace(free=50000))
        )

    def test_vault_files_never_create_history(self):
        for suffix, extension in ((".vault", ".cipher"), (".backup.vault", ".snapshot")):
            root = self.root / ("work" + suffix)
            root.mkdir()
            file = root / ("a" * 32 + extension)
            file.write_bytes(b"sample")
            alias = self.root / ("alias" + extension)
            alias.symlink_to(root, target_is_directory=True)
            for selected in (file, alias / file.name):
                with self.assertRaisesRegex(Error, "vault directory"):
                    space.inspect(selected, 0, record=True)
                self.assertFalse(growth.location(selected).exists())

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(["storage", *args]), 0)
        return output.getvalue()

    def test_observations_and_retention(self):
        self.assertIn("no baseline", self.command())
        self.assertFalse(self.file.parent.exists())
        initial = space.measure(self.path)["allocated"]
        for index in range(40):
            self.day.return_value = 740000 + index
            self.free.return_value.free -= 100
            self.command("--record-day")
        self.assertEqual(len(json.loads(self.file.read_bytes())), 31)
        self.assertNotIn("private-name", self.file.read_text())
        self.assertNotIn("synthetic", self.file.read_text())
        self.assertEqual(self.file.stat().st_mode & 0o077, 0)
        snapshot = self.file.read_bytes()
        Path(str(self.path) + "-wal").write_bytes(b"x" * 32768)
        current = json.loads(self.command("--json"))
        self.assertEqual(current, web.view(self.path, "view=storage", None, False)[2])
        self.assertEqual(self.file.read_bytes(), snapshot)
        stats = current["growth"]
        self.assertEqual(stats["reserve_days"], 460)
        for key in ("week", "month"):
            self.assertEqual(stats[key]["bytes"], current["allocated"] - initial)
            self.assertEqual(next(iter(stats[key]["categories"])), "Write-ahead log")
        self.assertIn("Write-ahead log", self.command())
        self.assertIn("Imports", self.command("--import-day"))
        self.assertIsNone(json.loads(self.command("--record-day", "--json"))["growth"]["reserve_days"])
        self.assertEqual(growth.pressure({}, 0, -1), 0)

    def test_sparse_or_unstable(self):
        week = {n: dict(free=1000 - n * 5, imported=False) for n in range(8)}
        self.assertEqual(growth.pressure(week, 7, 21), 5)
        self.assertIsNone(growth.pressure(week, 7, 21, free=700))
        for free in (500, 969, 1000):
            week[7]["free"] = free
            self.assertIsNone(growth.pressure(week, 7, 21))
        self.assertIsNone(growth.pressure(week, 8, 21))

    def test_simultaneous_and_failed_save(self):
        def save(i):
            return space.inspect(self.path, 0, record=True, imported=i == 1)

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertTrue(all(r["growth"]["samples"] == 1 for r in pool.map(save, range(8))))
        snapshot = self.file.read_bytes()
        self.assertTrue(json.loads(snapshot)[0]["imported"])
        with patch("dailies.growth.write_snapshot", side_effect=OSError):
            with self.assertRaises(Error):
                self.command("--record-day")
        self.day.return_value -= 1
        self.assertIn(growth.INVALID, self.command())
        with self.assertRaises(Error):
            self.command("--record-day")
        self.assertEqual(self.file.read_bytes(), snapshot)
        for data in ("[{}]", "null", "!" * 17000):
            self.file.write_text(data)
            self.assertIn(growth.INVALID, self.command())
        protected = self.root / "example.vault"
        protected.mkdir()
        (protected / ("f" * 32 + ".cipher")).write_bytes(b"sample")
        with patch.dict(os.environ, DAILIES_DB=str(protected)):
            report = self.command()
            self.assertIn("allocated", report)
            self.assertNotIn("History", report)
            self.assertNotIn("daily samples", report)
        self.assertNotIn("growth", space.inspect(protected, 0))
        with self.assertRaises(Error):
            space.inspect(protected, 0, record=True)
