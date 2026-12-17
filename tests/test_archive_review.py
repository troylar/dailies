"""The operator sees a decision without private evidence or tracker writes."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric import mldsa

from dailies import archive_review, cli, custody, retention
from dailies.tracker import Error


class ArchiveReviewTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, DAILIES_DB=str(self.root / "unopened.db")))
        self.path = self.root / "private #1.db"
        self.pins = self.root / "private.json"
        self.args = [str(self.path), "--checkpoint", str(self.pins)]
        self.custodian = mldsa.MLDSA65PrivateKey.generate()
        self.owner = mldsa.MLDSA65PrivateKey.generate()
        self.stream = retention.Stream(
            "vault",
            "private",
            self.custodian.public_key().public_bytes_raw(),
            self.owner.public_key().public_bytes_raw(),
        )
        self.current = None
        with closing(sqlite3.connect(self.path)) as db:
            custody.initialize(db)
            retention.initialize(db)

    def change(self, *, closed=date(2020, 1, 1), expected=1, **changes):
        rule = retention.Schedule("private", "example", "release", expected, closed, 0, **changes)
        with closing(sqlite3.connect(self.path)) as db:
            signature = self.stream.preview(db, self.current, rule).sign(self.owner)
            self.current = self.stream.apply(db, self.current, rule, signature)
        self.pins.write_bytes(archive_review.checkpoint(self.stream, self.current))

    def put(self, payload=b"private", seq=1):
        with closing(sqlite3.connect(self.path)) as db:
            custody.submit(db, self.custodian, self.stream.custodian, "vault", "private", seq, payload)

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(["archive-review", *args]), 0)
        self.assertNotIn("private", output.getvalue())
        self.assertNotIn(self.stream.owner.hex(), output.getvalue())
        return output.getvalue()

    def read(self):
        result = json.loads(self.command(*self.args, "--json"))
        self.assertFalse(result["deletion_authorized"])
        self.assertFalse(result["demo"])
        return result

    def denied(self, *args):
        with redirect_stdout(io.StringIO()) as output, self.assertRaises(Error) as error:
            cli.main(["archive-review", *args])
        self.assertEqual(output.getvalue(), "")
        self.assertNotIn("private", str(error.exception))

    def test_decisions(self):
        self.change(closed=None)
        self.assertIn("Due unknown", self.command(*self.args))
        self.change()
        self.assertEqual(self.read()["missing"], 1)
        self.put()
        self.assertIn("Owner review required", self.command(*self.args))
        self.assertEqual(self.read()["decision"], "owner review")
        with self.assertRaises(Error):
            self.put(b"other")
        self.assertEqual(self.read()["conflicts"], 1)
        self.change(place=("private", "second"))
        before = {p: p.read_bytes() for p in self.root.iterdir()}
        self.assertIn("Active holds 2", self.command(*self.args))
        self.assertEqual(self.read()["decision"], "retain")
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})
        self.assertNotIn(self.root / "unopened.db", before)

    def test_sequence_reconciliation(self):
        self.change(expected=8, place=("private",))
        for seq in (8, 4, 5, 1, 4):
            self.put(seq=seq)
        with self.assertRaises(Error):
            self.put(b"disputed", seq=4)
        before = {p: p.read_bytes() for p in self.root.iterdir()}
        self.assertNotIn("sequences", self.command(*self.args))
        summary = self.read()
        self.assertNotIn("sequences", summary)
        detail = json.loads(self.command(*self.args, "--sequences", "--json"))
        self.assertEqual(detail.pop("sequences"), {"missing": [[2, 3], [6, 7]], "conflicts": [[4, 4]]})
        self.assertEqual(summary, detail)
        self.assertEqual(summary["reason"], "held")
        text = self.command(*self.args, "--sequences")
        self.assertIn("Missing sequences · 2–3, 6–7", text)
        self.assertIn("Conflicting sequences · 4", text)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})
        self.put(seq=2)
        self.assertIn("Missing sequences · 3, 6–7", self.command(*self.args, "--sequences"))
        self.pins.write_bytes(b"{}")
        self.denied(*self.args, "--sequences", "--json")

    def test_sequence_limits(self):
        self.change(expected=custody.MAX_SEQUENCE)
        self.assertIn("Missing sequences · 1–10000", self.command(*self.args, "--sequences"))
        self.assertIn("Conflicting sequences · none", self.command("--demo", "--sequences"))
        numbers = tuple(range(1, custody.MAX_SEQUENCE, 2))
        pairs = archive_review._ranges(numbers)
        self.assertEqual(pairs, [(n, n) for n in numbers])
        self.assertTrue(
            all(
                len(line) <= 40 for line in archive_review._sequence_text("Missing", pairs, 40).splitlines()
            )
        )

    def test_checkpoint_errors_and_retry(self):
        self.change()
        old = self.pins.read_bytes()
        self.change(place=("private",))
        valid = self.pins.read_bytes()
        for data in (old, b"[]", b"{}", b"x" * 13000, b'{"a":1,"a":2}', valid[:-1] + b',"extra":1}'):
            self.pins.write_bytes(data)
            self.denied(*self.args)
        self.pins.write_bytes(valid)
        self.assertEqual(self.read()["holds"], 1)

    def test_offline_only(self):
        self.change()
        for suffix in ("-wal", "-shm", "-journal"):
            side = Path(str(self.path) + suffix)
            side.touch()
            self.denied(*self.args)
            side.unlink()
        original = self.path.stat()
        with patch.object(
            archive_review.readiness, "inventory", side_effect=[(original, {}), (original, {"-wal": 0})]
        ):
            self.denied(*self.args)
        self.path.write_bytes(b"private")
        self.denied(*self.args)
        self.path.unlink()
        self.denied(*self.args)
        self.assertFalse(self.path.exists())

    def test_demo_and_usage(self):
        self.denied()
        self.denied(*self.args, "--demo")
        self.assertIn("Demo · Keep records", self.command("--demo"))
        result = json.loads(self.command("--demo", "--json"))
        self.assertTrue(result["demo"])
        self.assertEqual(result["holds"], 2)
        self.assertFalse((self.root / "unopened.db").exists())
