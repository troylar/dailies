"""Independent archive evidence, including failures at the commit boundary."""

import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric import mldsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from dailies import custody
from dailies.tracker import Error


class CustodyTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "archive.db"
        self.db = self.enterContext(closing(sqlite3.connect(self.path)))
        custody.initialize(self.db)
        self.key = mldsa.MLDSA65PrivateKey.generate()
        self.pin = self.key.public_key().public_bytes_raw()
        self.other = mldsa.MLDSA65PrivateKey.generate()
        self.cipher = AESGCM(AESGCM.generate_key(bit_length=256))
        self.packets = [
            self.cipher.encrypt(n.to_bytes(12), name, None)
            for n, name in enumerate((b"draft", b"review", b"withdrawn"), 1)
        ]

    def put(self, n=1, *, db=None, stream="alpha", packet=None):
        return custody.submit(
            db or self.db,
            self.key,
            self.pin,
            "vault",
            stream,
            n,
            self.packets[n - 1] if packet is None else packet,
        )

    def read(self, expected=3):
        return custody.recover(self.db, self.pin, "vault", "alpha", expected)

    def test_independent_reconstruction(self):
        self.assertEqual(self.read().missing, (1, 2, 3))
        source = self.path.with_name("source")
        source.write_bytes(self.packets[1])
        proof = self.put(2, packet=source.read_bytes())
        self.put(1, stream="other")
        self.assertEqual(self.read(), custody.Recovery(None, (1, 3), ()))
        self.assertEqual(self.put(2), proof)
        self.put(3)
        self.put(1)
        source.unlink()
        self.db.close()
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            result = custody.recover(db, self.pin, "vault", "alpha", 3)
        self.assertEqual(result.records, tuple(self.packets))
        self.assertEqual(
            [self.cipher.decrypt(i.to_bytes(12), p, None) for i, p in enumerate(result.records, 1)],
            [b"draft", b"review", b"withdrawn"],
        )

    def test_receipt_binding(self):
        proof = self.put()
        args = [self.pin, "vault", "alpha", 1, self.packets[0], proof]
        custody.verify(*args)
        for idx, value in enumerate(
            [
                self.other.public_key().public_bytes_raw(),
                "other",
                "beta",
                2,
                self.packets[1],
                bytes(len(proof)),
            ]
        ):
            with self.subTest(idx=idx), self.assertRaises(Error):
                custody.verify(*args[:idx], value, *args[idx + 1 :])
        with self.assertRaises(Error):
            custody.verify(*args[:-1], proof[:-1])
        with self.assertRaises(Error):
            custody.submit(
                self.db, self.other, self.other.public_key().public_bytes_raw(), "vault", "alpha", 2, b"x"
            )
        with self.db:
            self.db.execute("UPDATE custody SET payload=?", (b"replacement",))
        with self.assertRaises(Error):
            self.read()

    def test_concurrent_retry_and_quarantine(self):
        def submit(_):
            with closing(sqlite3.connect(self.path)) as db:
                return self.put(db=db)

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(len(set(pool.map(submit, range(8)))), 1)
        with self.assertRaisesRegex(Error, "quarantined"):
            self.put(packet=self.packets[1])
        with self.assertRaisesRegex(Error, "already in conflict"):
            self.put()
        self.assertEqual(self.read(1), custody.Recovery(None, (), (1,)))
        digest, evidence = self.db.execute("SELECT payload,receipt FROM custody WHERE slot=1").fetchone()
        self.assertEqual(len(digest), 32)
        with self.assertRaisesRegex(Error, "Invalid custody"):
            custody.verify(self.pin, "vault", "alpha", 1, digest, evidence)
        with self.db:
            self.db.execute("DELETE FROM custody WHERE slot=0")
        with self.assertRaisesRegex(Error, "Incomplete"):
            self.put()

    def test_failed_signing_and_transaction_boundaries(self):
        with self.assertRaisesRegex(Error, "signing key"):
            custody.submit(self.db, None, self.pin, "vault", "alpha", 1, b"x")
        with self.assertRaisesRegex(Error, "receipt"):
            custody.submit(self.db, self.other, self.pin, "vault", "alpha", 1, b"x")
        self.db.execute("BEGIN")
        with self.assertRaises(Error):
            self.put()
        with self.assertRaises(Error):
            self.read()
        self.db.rollback()
        self.db.execute("""CREATE TRIGGER interrupted BEFORE INSERT ON custody
                            BEGIN SELECT RAISE(ROLLBACK,'interrupted'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.put()
        self.assertEqual(self.db.execute("SELECT count(*) FROM segments").fetchone(), (0,))
        self.db.execute("DROP TRIGGER interrupted")
        self.put()
        self.assertEqual(self.read(1).records, (self.packets[0],))

    def test_limits(self):
        for value in (True, 0, 10001):
            with self.assertRaises(Error):
                self.read(value)
        for value in (b"", bytes(custody.MAX_RECORD + 1)):
            with self.assertRaises(Error):
                self.put(packet=value)
        with self.assertRaises(Error):
            self.put(stream="../outside")
        with patch.object(custody, "MAX_SEGMENT", len(self.packets[0])):
            self.put()
            self.put()
            with self.assertRaisesRegex(Error, "new archive segment"):
                self.put(2)
        self.put(2)
        with self.assertRaisesRegex(Error, "expected archive"):
            self.read(1)
        with patch.object(custody, "MAX_SEGMENT", 1), self.assertRaisesRegex(Error, "recovery limit"):
            self.read()
