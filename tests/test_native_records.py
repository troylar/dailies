"""Independent native archive rehearsal and failure controls."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tools import native_records as native


class NativeRecords(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for owner in ("Windows", "macOS", "Linux"):
            out = self.folder / owner
            native.publish(out, owner)
            (fixture,) = out.iterdir()
            fixture.rename(self.folder / fixture.name)
            out.rmdir()
        self.path = self.folder / "Linux.json"

    def test_source_commands(self):
        command = [sys.executable, "-m", "tools.native_records"]
        root = Path(native.__file__).resolve().parents[1]
        result = subprocess.check_output([*command, "read", self.folder], cwd=root, text=True)
        self.assertEqual(result.count("verified both holds"), 3)
        output = self.folder / "published"
        subprocess.run([*command, "publish", output], cwd=root, check=True)
        (item,) = output.iterdir()
        self.assertEqual(item.read_bytes(), (self.folder / item.name).read_bytes())

    def test_replay_and_release(self):
        before = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        self.assertEqual(
            json.loads(before["Linux.json"]),
            dict(
                publisher="Linux",
                format="synthetic-v1",
                packets=[[1, "draft"], [2, "review"], [3, "withdrawn"]],
                holds=["audit", "review"],
            ),
        )
        with patch.object(native.drill, "_recover", wraps=native.drill._recover) as replay:
            native.read_all(self.folder)
            self.assertEqual(replay.call_count, 3)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.folder.iterdir()})

    def test_incomplete_history_or_holds(self):
        original = self.path.read_bytes()
        for body in (
            original.replace(b',[3,"withdrawn"]', b""),
            original.replace(b'[2,"review"]', b'[2,"review"],[2,"other"]'),
            original.replace(b'"audit",', b""),
            original.replace(b"Linux", b"macOS"),
            original + b"x" * 1024,
            b"{",
        ):
            self.path.write_bytes(body)
            with self.subTest(body=body[:50]), self.assertRaises(ValueError):
                native.read_all(self.folder)
        self.path.unlink()
        with self.assertRaises(ValueError):
            native.read_all(self.folder)
        self.path.mkdir()
        with self.assertRaises(ValueError):
            native.read_all(self.folder)

    def test_publication_validates_source_before_writing(self):
        output = self.folder / "out"
        with self.assertRaises(ValueError):
            native.publish(output, "Other")
        with patch.object(native.drill, "_deliver", wraps=self.lose_hold), self.assertRaises(ValueError):
            native.publish(output, "Linux")
        self.assertFalse(output.exists())

    @staticmethod
    def lose_hold(folder, archive, deliver=native.drill._deliver):
        deliver(folder, archive)
        with closing(sqlite3.connect(archive)) as db, db:
            db.execute("DELETE FROM holds WHERE name='review'")

    def test_disagreement_on_rebuild(self):
        with (
            patch.object(native.drill, "receive", return_value="duplicate"),
            self.assertRaises(RuntimeError),
        ):
            native.read_all(self.folder)
        with patch.object(native, "snapshot", return_value=b"changed"), self.assertRaises(RuntimeError):
            native.read_all(self.folder)
        with patch.object(native.drill, "_recover", return_value={}), self.assertRaises(RuntimeError):
            native.read_all(self.folder)
