"""Exercise encrypted reports through the ordinary folder publisher and receiver."""

import builtins
import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from cryptography.exceptions import InvalidTag, UnsupportedAlgorithm

from dailies import cli, rollouts, team, team_crypto, web
from dailies.storage import Store
from dailies.tracker import Error


class EncryptedTeam(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "shared"
        self.folder.mkdir()
        self.db = self.root / "publisher.db"
        self.writer = Store(self.db, clock=lambda: 1780000000)
        self.addCleanup(self.writer.db.close)
        self.writer.write("INV-8", "plan", "Riley", project="Portal", title="Password reset check")
        self.writer.write("INV-8", "add", "Riley", name="Confirm recovery")
        self.signing = self.root / "publisher.key"
        self.public = rollouts.generate(self.signing)["public_key"]
        self.trust = self.root / "trust.yaml"
        self.recipients = self.root / "recipients.yaml"
        self.sam = self.root / "sam.key"
        self.maya = self.root / "maya.key"
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["team-keygen", str(self.sam), "--json"]), 0)
        self.sam_public = json.loads(out.getvalue())["public_key"]
        self.maya_public = team_crypto.keygen(self.maya)["public_key"]
        self.recipients.write_text(json.dumps([self.sam_public, self.maya_public]))

    def publish(self, **opts):
        return team.publish(
            self.writer,
            self.folder,
            ["Portal"],
            "Riley",
            signing_key=self.signing,
            exchange="portal",
            recipients=self.recipients,
            **opts,
        )

    def authorize(self, receipt, **changes):
        record = dict(owner="Riley", projects=["Portal"], minimum_revision=1, public_key=self.public)
        self.trust.write_text(
            json.dumps(
                dict(
                    version=1,
                    exchange="portal",
                    publishers={receipt["source"]: dict(record, **changes)},
                )
            )
        )

    def view(self, private):
        return team.Folder(self.folder, self.trust, private)

    def test_recipient_removal_and_unsigned_downgrade(self):
        first = self.publish()
        path = Path(first["file"])
        first_bytes = path.read_bytes()
        self.authorize(first)
        for text in (b"Password reset check", b"Portal", b"INV-8", b"Confirm recovery"):
            self.assertNotIn(text, first_bytes)
        sam, maya = self.view(self.sam), self.view(self.maya)
        for reader in (sam, maya):
            docs, warnings = reader.read(1780000000)
            self.assertEqual(warnings, [])
            self.assertEqual(docs[0]["issues"][0]["title"], "Password reset check")
        status, etag, body = web.view(
            self.root / "unused-db", "view=team", None, False, shared=sam, sample_time=1780000000
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["encrypted"])
        self.assertFalse((self.root / "unused-db").exists())
        self.assertEqual(web.view(self.root / "unused-db", "view=team", etag, False, shared=sam)[0], 304)
        self.assertEqual(team.Folder(self.folder, self.trust).read(1780000000)[0], [])
        other = self.root / "other.key"
        team_crypto.keygen(other)
        self.assertEqual(self.view(other).read(1780000000)[0], [])
        self.recipients.write_text(json.dumps([self.sam_public]))
        self.writer.write("INV-8", "done", "Riley", id=1)
        second = self.publish()
        self.assertEqual(sam.read(1780000000)[0][0]["revision"], 2)
        self.assertEqual(maya.read(1780000000)[0], [])
        restarted = self.view(self.maya)
        self.assertEqual(restarted.read(1780000000)[0], [])
        Path(second["file"]).unlink()
        self.assertEqual(restarted.read(1780000000)[0], [])
        with self.assertRaisesRegex(Error, "Use --recipients"):
            team.publish(self.writer, self.folder, ["Portal"], "Riley")
        path.unlink()
        with self.assertRaisesRegex(Error, "Use --recipients"):
            team.publish(self.writer, self.folder, ["Portal"], "Riley")
        self.recipients.write_text(json.dumps([self.sam_public, self.maya_public]))
        self.publish()
        self.assertEqual(restarted.read(1780000000)[0][0]["revision"], 3)

    def test_encrypted_reader_withholds_an_earlier_plaintext_generation(self):
        earlier = team.publish(self.writer, self.folder, ["Portal"], "Riley")
        encrypted = self.publish()
        self.authorize(encrypted)
        reader = self.view(self.sam)
        reports, warnings = reader.read(1780000000)
        self.assertEqual([report["revision"] for report in reports], [2])
        self.assertTrue(any(Path(earlier["file"]).name in warning for warning in warnings))
        Path(encrypted["file"]).unlink()
        self.assertEqual(self.view(self.sam).read(1780000000)[0], [])

    def test_envelope_authenticity_and_receiver_scope(self):
        receipt = self.publish()
        self.authorize(receipt)
        path = Path(receipt["file"])
        envelope = json.loads(path.read_text())
        publishers = {receipt["source"]: bytes.fromhex(self.public)}
        header = team_crypto.verify(envelope, "portal", publishers)
        private = team_crypto.recipient_key(self.sam)
        for changed, message in (
            (dict(envelope, signature=0), "authenticated"),
            (dict(envelope, header=dict(envelope["header"], exchange="other")), "trusted exchange"),
            (dict(envelope, recipients={}), "recipient slots"),
            (dict(envelope, ciphertext=team_crypto.pack(b"tampering")), "signature failed"),
        ):
            path.write_text(json.dumps(changed))
            with self.assertRaisesRegex(Error, message):
                team_crypto.verify(changed, "portal", publishers)
            self.assertEqual(self.view(self.sam).read(1780000000)[0], [])
        path.write_text(json.dumps(envelope))
        self.authorize(receipt, minimum_revision=2)
        self.assertEqual(self.view(self.sam).read(1780000000)[0], [])
        self.authorize(receipt, projects=["Other"])
        self.assertEqual(self.view(self.sam).read(1780000000)[0], [])
        ident = private[2]
        for changed, message in (
            (dict(envelope, nonce=team_crypto.pack(b"short")), "could not be opened"),
            (dict(envelope, recipients={ident: team_crypto.pack(b"short")}), "could not be opened"),
        ):
            with self.assertRaisesRegex(Error, message):
                team_crypto.open_bundle(changed, header, private, team.MAX_BYTES)
        with (
            patch.object(team_crypto.AESGCM, "decrypt", side_effect=InvalidTag),
            self.assertRaisesRegex(Error, "could not be opened"),
        ):
            team_crypto.open_bundle(envelope, header, private, team.MAX_BYTES)
        bundle = team_crypto.open_bundle(envelope, header, private, team.MAX_BYTES)
        changed = copy.deepcopy(bundle)
        changed["snapshot"]["revision"] = 7
        with (
            patch.object(team_crypto.AESGCM, "decrypt", return_value=team.encoded(changed)),
            self.assertRaisesRegex(Error, "header mismatch"),
        ):
            team_crypto.open_bundle(envelope, header, private, team.MAX_BYTES)

    def test_unsupported_encryption_gives_setup_error(self):
        real_import = builtins.__import__

        def without_hpke(name, *args, **kwargs):
            if name == "cryptography.hazmat.primitives.hpke":
                raise ImportError("HPKE missing")
            return real_import(name, *args, **kwargs)

        with (
            patch.object(builtins, "__import__", side_effect=without_hpke),
            self.assertRaisesRegex(Error, "encrypted-team extra"),
        ):
            team_crypto.primitives()
        with (
            patch(
                "cryptography.hazmat.primitives.hpke.Suite", side_effect=UnsupportedAlgorithm("unavailable")
            ),
            self.assertRaisesRegex(Error, "ML-KEM support"),
        ):
            team_crypto.primitives()

    def test_recipient_setup_refuses_invalid_inputs(self):
        for value, error in (
            (b"x: [", "Invalid encrypted team recipient YAML"),
            (b"[]", "1–64"),
            (b"[0]", "Invalid encrypted team bytes"),
            (json.dumps([self.sam_public, self.sam_public]).encode(), "Duplicate team recipient"),
        ):
            self.recipients.write_bytes(value)
            with self.assertRaisesRegex(Error, error):
                team_crypto.recipient_list(self.recipients)
        with self.assertRaisesRegex(Error, "require --exchange"):
            team.publish(self.writer, self.folder, ["Portal"], "Riley", recipients=self.recipients)
        with self.assertRaisesRegex(Error, "with --team-trust"):
            self.view_without_trust()
        self.sam.write_bytes(b"short")
        with self.assertRaisesRegex(Error, "Invalid team recipient key"):
            team_crypto.recipient_key(self.sam)

    def view_without_trust(self):
        return team.Folder(self.folder, recipient_key=self.sam)
