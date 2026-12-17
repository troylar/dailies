"""Owner decisions are separate from ciphertext custody and never authorize deletion."""

import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import date
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import mldsa

from dailies import custody, retention
from dailies.tracker import Error


class RetentionTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "records.db"
        self.db = self.enterContext(closing(sqlite3.connect(self.path)))
        custody.initialize(self.db)
        retention.initialize(self.db)
        self.key = mldsa.MLDSA65PrivateKey.generate()
        self.owner = mldsa.MLDSA65PrivateKey.generate()
        self.stream = retention.Stream(
            "vault",
            "alpha",
            self.key.public_key().public_bytes_raw(),
            self.owner.public_key().public_bytes_raw(),
        )
        self.rule = retention.Schedule("v1", "us", "release", 1, date(2024, 2, 28), 2)
        self.day = date(2024, 3, 1)
        self.pin = None

    def put(self, raw=b"opaque"):
        custody.submit(self.db, self.key, self.stream.custodian, "vault", "alpha", 1, raw)

    def change(self, **kw):
        rule = replace(self.rule, **kw)
        preview = self.stream.preview(self.db, self.pin, rule)
        signature = preview.sign(self.owner)
        for _ in range(2):
            self.assertEqual(self.stream.apply(self.db, self.pin, rule, signature), preview.digest)
        self.pin = preview.digest

    def check(self, reason):
        result = self.stream.review(self.db, self.pin, self.day)
        self.assertEqual(result.reason, reason)
        return result

    def test_overlapping_holds_survive_restart(self):
        self.put()
        self.change(place=("audit", "dispute"))
        rule = replace(self.rule, release=("audit",))
        preview = self.stream.preview(self.db, self.pin, rule)
        self.assertEqual(json.loads(preview.body)["holds"], ["dispute"])
        self.assertEqual(self.check("held").holds, ("audit", "dispute"))
        self.change(release=("audit",))
        self.db.close()
        self.db = self.enterContext(closing(sqlite3.connect(self.path)))
        self.assertEqual(self.check("held").holds, ("dispute",))
        self.change(release=("dispute",))
        self.check("needs owner review")
        self.assertEqual(self.db.execute("SELECT count(*) FROM schedules").fetchone(), (3,))
        self.assertEqual(self.db.execute("SELECT count(*) FROM custody").fetchone(), (1,))

    def test_due_floor_and_late_conflict(self):
        self.change()
        self.assertEqual(self.check("missing records").missing, (1,))
        self.put()
        self.day = date(2024, 2, 29)
        self.change(policy="v2", days=0)
        self.assertEqual(self.check("retention period").due, date(2024, 3, 1))
        self.day = date(2024, 3, 1)
        self.change(reopened=True)
        self.check("reopened")
        self.change(classification=None)
        self.check("missing classification")
        self.change(closed=None)
        self.check("missing closure")
        self.change()
        self.check("needs owner review")
        with self.assertRaises(Error):
            self.put(b"other")
        self.assertEqual(self.check("conflicting records").conflicts, (1,))

    def test_invalid_or_stale_decision(self):
        with self.assertRaises(Error):
            self.stream.review(self.db, None, self.day)
        with self.assertRaises(Error):
            replace(self.stream, owner=self.stream.custodian)
        preview = self.stream.preview(self.db, None, self.rule)
        for signer in (None, self.key):
            with self.assertRaises(Error):
                self.stream.apply(self.db, None, self.rule, preview.sign(signer))
        sig = preview.sign(self.owner)
        with self.assertRaises(Error):
            self.stream.apply(self.db, None, replace(self.rule, days=1), sig)
        self.change()
        old = self.pin
        self.change(place=("audit",))
        with self.assertRaises(Error):
            self.stream.review(self.db, old, self.day)
        with self.assertRaises(Error):
            self.stream.apply(self.db, None, self.rule, sig)
        with self.db:
            self.db.execute("DELETE FROM schedules WHERE revision=2")
        with self.assertRaises(Error):
            self.check("held")
        with self.db:
            self.db.execute("UPDATE schedules SET body=?", (b"{}",))
        with self.assertRaisesRegex(Error, "verify"):
            self.stream.review(self.db, old, self.day)

    def test_competing_owners_and_rollback(self):
        self.change()

        def propose(name):
            rule = replace(self.rule, place=(name,))
            return rule, self.stream.preview(self.db, self.pin, rule).sign(self.owner)

        options = [propose("one"), propose("two")]

        def apply(option):
            with closing(sqlite3.connect(self.path)) as db:
                try:
                    return self.stream.apply(db, self.pin, *option)
                except Error as exc:
                    self.assertIn("Competing", str(exc))
                    return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            winners = list(filter(None, pool.map(apply, options)))
        (self.pin,) = winners
        self.assertEqual(len(self.check("held").holds), 1)
        self.db.execute("""CREATE TRIGGER interrupted BEFORE INSERT ON schedules
                            BEGIN SELECT RAISE(ROLLBACK,'interrupted'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.change()
        self.check("held")

    def test_history_and_scope(self):
        self.change()
        self.change(place=("audit",))
        self.change(release=("audit",))
        self.assertEqual(self.stream.audit(self.db, self.pin), 3)
        with self.db:
            self.db.execute("DELETE FROM schedules WHERE revision=2")
        with self.assertRaisesRegex(Error, "Incomplete"):
            self.stream.audit(self.db, self.pin)
        with self.assertRaisesRegex(Error, "Incomplete"):
            self.check("missing records")
        with self.db:
            self.db.execute("UPDATE schedules SET stream='beta'")
        with self.assertRaisesRegex(Error, "scope"):
            replace(self.stream, stream="beta").review(self.db, self.pin, self.day)

    def test_invalid_changes(self):
        self.change(expected=2)
        for kw in (
            dict(expected=1),
            dict(days=True),
            dict(closed=date.max),
            dict(place=("a", "a")),
            dict(release=("absent",)),
            dict(classification=""),
            dict(place=("x",) * 129),
        ):
            with self.subTest(kw=kw), self.assertRaises(Error):
                self.stream.preview(
                    self.db,
                    self.pin,
                    replace(self.rule, **({"expected": 2} | kw)),
                )
        self.check("missing records")
