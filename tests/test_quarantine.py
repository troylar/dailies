"""Only synthetic, opaque payloads enter the disconnected staging store."""

import hashlib
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

from dailies import quarantine as q
from dailies.tracker import Error


class Quarantine(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "held.db"
        self.db = self.enterContext(closing(sqlite3.connect(self.path)))
        self.key, self.scope, self.rev = (os.urandom(32) for _ in range(3))
        self.body = b"opaque local fixture: example.txt"
        self.digest = hashlib.sha256(self.body).digest()
        self.limits = dict(max_bytes=128, byte_budget=2 * len(self.body), slots=2)
        q.initialize(self.db, self.key, self.scope)

    def stage(self, rev=None, body=None, **limits):
        blob = self.body if body is None else body
        return q.hold(
            self.db,
            self.key,
            self.scope,
            self.rev if rev is None else rev,
            hashlib.sha256(blob).digest(),
            blob,
            **(self.limits | limits),
        )

    def test_identity_and_replay(self):
        with self.assertRaises(Error):
            q.verify(self.db, self.key, self.scope, self.rev, self.digest)
        self.assertTrue(self.stage())
        self.assertFalse(self.stage(slots=1))
        with self.assertRaises(Error):
            self.stage(body=b"other")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertIsNone(q.verify(db, self.key, self.scope, self.rev, self.digest))
        raw = self.path.read_bytes()
        for value in (self.body, self.digest, self.key):
            self.assertNotIn(value, raw)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_boundaries(self):
        for options in [
            dict(slots=0),
            dict(max_bytes=1),
            dict(max_bytes=q.MAX_BYTES + 1),
            dict(slots=201),
            dict(byte_budget=True),
            dict(byte_budget=1),
            dict(body=b""),
            dict(rev=b"x"),
        ]:
            with self.subTest(options=options), self.assertRaises(Error):
                self.stage(**options)
        with self.assertRaises(Error):
            q.hold(self.db, self.key, self.scope, self.rev, self.digest, b"changed", **self.limits)
        self.assertTrue(self.stage(max_bytes=len(self.body)))
        self.assertTrue(self.stage(os.urandom(32)))
        with self.assertRaisesRegex(Error, "limit"):
            self.stage(os.urandom(32), slots=3)

    def test_fail_closed(self):
        with self.assertRaises(Error):
            q.initialize(self.db, self.key, self.scope)
        self.db.execute("BEGIN")
        with self.assertRaises(Error):
            self.stage()
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()
        for key, scope in [(os.urandom(32), self.scope), (self.key, os.urandom(32))]:
            with self.assertRaises(Error):
                q.hold(self.db, key, scope, self.rev, self.digest, self.body, **self.limits)
        self.assertTrue(self.stage())
        with self.db:
            self.db.execute("UPDATE held SET revision=?", (self.scope,))
        with self.assertRaises(Error):
            self.stage(self.scope)
        with self.db:
            self.db.execute("UPDATE held SET sealed=X'00'")
        with self.assertRaises(Error):
            self.stage(self.scope)

    def test_competing_writers(self):
        barrier = Barrier(2)

        def write(rev):
            with closing(sqlite3.connect(self.path)) as db:
                barrier.wait(timeout=10)
                try:
                    return q.hold(
                        db,
                        self.key,
                        self.scope,
                        rev,
                        self.digest,
                        self.body,
                        **(self.limits | dict(slots=1)),
                    )
                except Error as error:
                    self.assertIn("limit", str(error))
                    return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(write, [self.rev, os.urandom(32)]), [True, False])

    def test_reject_inconsistent_budget(self):
        self.stage()
        with self.db:
            self.db.execute("UPDATE held SET sealed=X'00'")
        with self.assertRaisesRegex(Error, "Cannot verify"):
            self.stage(os.urandom(32))
