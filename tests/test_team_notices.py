"""Two disconnected receivers use the same notice with separate local approval."""

import io
import json
import os
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import patch

from dailies import cli, rollouts, team_checkpoints
from dailies.storage import Store
from dailies.tracker import Error


class Notices(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.a, self.b = self.root / "one.db", self.root / "two.db"
        for receiver in (self.a, self.b):
            with closing(Store(receiver).db):
                pass
        self.private = self.root / "authority.key"
        self.authority = rollouts.generate(self.private)["public_key"]
        self.subject = rollouts.generate(self.root / "publisher.key")["public_key"]
        self.path = self.root / "notice.json"
        self.review = ["team-retire", "--exchange", "portal", "--notice", str(self.path)]
        self.trust = ["--authority", self.authority]
        self.sign = [
            "team-notice",
            "--exchange",
            "portal",
            "--public-key",
            self.subject,
            "--signing-key",
            str(self.private),
            "--output",
            str(self.path),
            "--expires",
            "2099-01-01",
        ]

    def command(self, receiver, *args):
        with patch.dict(os.environ, DAILIES_DB=str(receiver)), redirect_stdout(io.StringIO()) as output:
            cli.main([*args, "--json"])
        return json.loads(output.getvalue())

    def test_local_consent(self):
        unused = self.root / "missing.db"
        signed = self.command(unused, *self.sign)
        self.assertFalse(unused.exists())
        with self.assertRaises(FileExistsError):
            self.command(unused, *self.sign)
        args = self.review + self.trust
        proposal = self.command(self.a, *args)
        self.assertEqual(proposal["public_key"], self.subject)
        self.assertEqual(proposal["authority"], self.authority)
        self.assertEqual(proposal["notice_digest"], signed["notice_digest"])
        self.assertFalse(proposal["retired"])
        confirm = ["--confirm", proposal["confirmation"]]
        with self.assertRaisesRegex(Error, "Preview"):
            self.command(self.b, *args, *confirm)
        with self.assertRaisesRegex(Error, "Preview"):
            team_checkpoints.retire(self.a, "portal", self.subject, proposal["confirmation"])
        self.assertTrue(self.command(self.a, *args, *confirm)["changed"])
        self.assertFalse(self.command(self.a, *args, *confirm)["changed"])
        self.assertTrue(team_checkpoints.retire(self.a, "portal", self.subject, None)["retired"])
        self.assertFalse(self.command(self.b, *args)["retired"])
        with patch("dailies.team_notices.today", side_effect=[date(2098, 12, 31), date(2099, 1, 1)]):
            with self.assertRaisesRegex(Error, "expired"):
                self.command(self.b, *args)

        self.assertFalse(team_checkpoints.retire(self.a, "other", self.subject, None)["retired"])

    def test_invalid_or_replaced(self):
        self.command(self.a, *self.sign)
        raw = self.path.read_bytes()
        args = self.review + self.trust
        token = self.command(self.a, *args)["confirmation"]
        for invalid in (
            self.review,
            self.review + ["--authority", "00" * 32],
            self.review + ["--authority", "bad"],
            ["team-retire", "--exchange", "other", *args[3:]],
            ["team-retire", "--exchange", "portal", "--public-key", self.subject, *self.trust],
        ):
            with self.assertRaises(Error):
                self.command(self.a, *invalid)
        for bad in (
            b"{",
            b"{}",
            b"null",
            raw + b" ",
            raw.replace(self.subject.encode(), b"0" * 64),
            b"x" * 4097,
        ):
            self.path.write_bytes(bad)
            with self.assertRaises(Error):
                self.command(self.a, *args, "--confirm", token)
        self.path.unlink()
        self.command(self.a, *self.sign[:-1], "2099-01-02")
        with self.assertRaisesRegex(Error, "Preview"):
            self.command(self.a, *args, "--confirm", token)
        with patch("dailies.team_notices.today", return_value=date(2099, 1, 2)):
            with self.assertRaisesRegex(Error, "expired"):
                self.command(self.a, *args)
        self.assertFalse(self.command(self.a, *args)["retired"])
        for old, new in (
            (self.subject, self.authority),
            (self.subject, "bad"),
            ("portal", "BAD"),
            ("2099-01-01", "2000-01-01"),
        ):
            with self.assertRaises(Error):
                self.command(self.a, *(new if value == old else value for value in self.sign))

    def test_ml_dsa_notice(self):
        import hashlib

        from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PublicKey

        path = self.root / "notice.der"
        created = self.command(self.a, "team-notice-keygen", str(path))
        with self.assertRaises(FileExistsError):
            self.command(self.a, "team-notice-keygen", str(path))
        self.assertEqual(set(created), {"authority"})
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        sign = [*self.sign[:5], "--ml-dsa-key", str(path), *self.sign[7:]]
        signed = self.command(self.a, *sign)
        self.assertEqual(signed["authority"], created["authority"])
        envelope = json.loads(self.path.read_bytes())
        raw = bytes.fromhex(envelope["authority"])
        self.assertEqual(created["authority"], "mldsa65:" + hashlib.sha256(raw).hexdigest())
        body = json.dumps(envelope["body"], sort_keys=True, separators=(",", ":")).encode()
        MLDSA65PublicKey.from_public_bytes(raw).verify(
            bytes.fromhex(envelope["signature"]), body, b"dailies.team.retirement.mldsa65.v1"
        )
        args = [*self.review, "--authority", created["authority"]]
        with patch("dailies.team_notices._provider", side_effect=ImportError):
            with self.assertRaisesRegex(Error, "encrypted-team"):
                self.command(self.a, *args)
        preview = self.command(self.a, *args)
        self.assertEqual(preview["notice_digest"], signed["notice_digest"])
        for key in (self.authority, "mldsa65:" + "a" * 64):
            with self.assertRaisesRegex(Error, "authority type"):
                self.command(self.a, *self.review, "--authority", key)
        original = self.path.read_bytes()
        self.path.write_bytes(original.replace(self.subject.encode(), b"0" * 64))
        with self.assertRaises(Error):
            self.command(self.a, *args, "--confirm", preview["confirmation"])
        self.assertFalse(team_checkpoints.retire(self.a, "portal", self.subject, None)["retired"])
        self.path.write_bytes(original)
        self.assertTrue(self.command(self.a, *args, "--confirm", preview["confirmation"])["changed"])
        self.path.unlink()
        self.command(self.a, *self.sign)
        with self.assertRaises(Error):
            self.command(self.b, *args)

    def test_ml_dsa_key_errors(self):
        from cryptography.exceptions import UnsupportedAlgorithm
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        flags = [*self.sign[:5], "--ml-dsa-key", *self.sign[6:]]
        with self.assertRaisesRegex(Error, "ML-DSA"):
            self.command(self.a, *flags)
        self.private.write_bytes(
            Ed25519PrivateKey.generate().private_bytes(
                serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )
        with self.assertRaisesRegex(Error, "ML-DSA"):
            self.command(self.a, *flags)
        with patch("dailies.team_notices._provider", side_effect=UnsupportedAlgorithm("unsupported")):
            with self.assertRaisesRegex(Error, "encrypted-team"):
                self.command(self.a, "team-notice-keygen", str(self.path))
        self.assertFalse(self.path.exists())
