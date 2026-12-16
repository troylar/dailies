"""Exercise encrypted reports through the ordinary folder publisher and receiver."""

import builtins
import copy
import io
import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from cryptography.exceptions import InvalidTag, UnsupportedAlgorithm

from dailies import cli, kits, rollouts, team, team_checkpoints, team_crypto, web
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

    def test_failed_encrypted_replace_keeps_the_folder_protected(self):
        with patch.object(team.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            self.publish()
        self.assertEqual(list(self.folder.iterdir()), [])
        with self.assertRaisesRegex(Error, "Use --recipients"):
            team.publish(self.writer, self.folder, ["Portal"], "Riley")
        receipt = self.publish()
        self.assertEqual(receipt["revision"], 2)
        self.authorize(receipt)
        self.assertEqual(self.view(self.sam).read(1780000000)[0][0]["revision"], 2)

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

    def receiver_workspace(self):
        path = self.root / "receiving.db"
        with closing(Store(path).db):
            pass
        return path

    def checkpoint(self, workspace, recipient, *, as_json=True):
        with (
            patch.dict(os.environ, DAILIES_DB=str(workspace)),
            patch("dailies.cli.time.time", return_value=1780000000),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(
                cli.main(
                    [
                        "team-checkpoint",
                        "--team-folder",
                        str(self.folder),
                        "--team-trust",
                        str(self.trust),
                        "--recipient-key",
                        str(recipient),
                        *(["--json"] if as_json else []),
                    ]
                ),
                0,
            )
        return json.loads(output.getvalue()) if as_json else output.getvalue()

    def test_signed_notice_is_a_local_decision(self):
        first = self.publish()
        self.authorize(first)
        signer = self.root / "authority.key"
        authority = rollouts.generate(signer)["public_key"]
        notice = self.root / "retirement.json"
        with redirect_stdout(io.StringIO()):
            cli.main(
                [
                    "team-notice",
                    "--exchange",
                    "portal",
                    "--public-key",
                    self.public,
                    "--signing-key",
                    str(signer),
                    "--expires",
                    "2099-01-01",
                    "--output",
                    str(notice),
                ]
            )
        workspace = self.receiver_workspace()
        reader = team.Folder(self.folder, self.trust, self.sam, workspace)
        peer = self.root / "other.db"
        with closing(Store(peer).db):
            pass
        other = team.Folder(self.folder, self.trust, self.maya, peer)
        args = [
            "team-retire",
            "--exchange",
            "portal",
            "--notice",
            str(notice),
            "--authority",
            authority,
            "--json",
        ]
        with patch.dict(os.environ, DAILIES_DB=str(workspace)), redirect_stdout(io.StringIO()) as out:
            cli.main(args)
            token = json.loads(out.getvalue())["confirmation"]
            self.assertTrue(reader.read(1780000000)[0])
            cli.main([*args[:-1], "--confirm", token])
            self.assertIn("2099-01-01", out.getvalue())
        self.assertFalse(reader.read(1780000000)[0])
        self.assertTrue(other.read(1780000000)[0])
        self.publish()
        self.assertFalse(team.Folder(self.folder, self.trust, self.sam, workspace).read(1780000000)[0])
        self.assertEqual(other.read(1780000000)[0][0]["revision"], 2)

    def test_retirement_survives_cached_reports_restart_and_trust_rollback(self):
        workspace = self.receiver_workspace()
        first = self.publish()
        self.authorize(first)
        old = self.trust.read_bytes()
        reader = team.Folder(self.folder, self.trust, self.sam, workspace)
        _, tag, _ = web.view(workspace, "view=team", None, False, shared=reader)
        self.assertTrue(reader.read(1780000000)[0])
        flags = ["team-retire", "--exchange", "portal", "--public-key", self.public]

        def run(*extra):
            with patch.dict(os.environ, DAILIES_DB=str(workspace)), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main([*flags, *extra, "--json"]), 0)
            return json.loads(out.getvalue())

        preview = run()
        self.assertFalse(preview["retired"])
        self.assertTrue(reader.read(1780000000)[0])
        confirm = ("--confirm", preview["confirmation"])
        self.assertTrue(run(*confirm)["changed"])
        self.assertFalse(run(*confirm)["changed"])
        status, _, body = web.view(workspace, "view=team", tag, False, shared=reader)
        self.assertEqual(status, 200)
        self.assertNotIn("Password reset check", json.dumps(body))
        self.assertIn("retired", json.dumps(body))
        self.assertEqual(len(body["team"]["warnings"]), 1)
        self.assertEqual(self.checkpoint(workspace, self.sam)["observed"], 0)
        self.assertTrue(self.view(self.sam).read(1780000000)[0])
        self.assertFalse(team.Folder(self.folder, self.trust, self.maya, workspace).read(1780000000)[0])
        self.recipients.write_text(json.dumps([self.sam_public]))
        self.publish()
        self.assertEqual(self.checkpoint(workspace, self.maya)["observed"], 0)
        self.signing = self.root / "new.key"
        self.public = rollouts.generate(self.signing)["public_key"]
        self.folder = self.root / "replacement"
        self.folder.mkdir()
        replacement = self.publish()
        self.authorize(replacement)
        self.assertTrue(team.Folder(self.folder, self.trust, self.sam, workspace).read(1780000000)[0])
        reader.read(1780000000)
        self.trust.write_bytes(old)
        self.assertFalse(reader.read(1780000000)[0])
        self.assertFalse(team.Folder(reader.path, self.trust, self.sam, workspace).read(1780000000)[0])

    def test_retirement_is_scoped_and_atomic(self):
        path = self.receiver_workspace()
        first = self.publish()
        self.authorize(first)
        reader = team.Folder(self.folder, self.trust, self.sam, path)
        self.assertTrue(reader.read(1780000000)[0])
        retire = team_checkpoints.retire
        token = retire(path, "portal", self.public, None)["confirmation"]
        with self.assertRaisesRegex(Error, "Preview"):
            retire(path, "other", self.public, token)
        with self.assertRaisesRegex(Error, "Preview"):
            retire(self.db, "portal", self.public, token)
        with closing(Store(path, existing=True).db) as db, db:
            db.execute(
                "CREATE TRIGGER interrupt BEFORE INSERT ON metadata BEGIN SELECT RAISE(ABORT,'interrupted'); END"
            )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "interrupted"):
                retire(path, "portal", self.public, token)
            db.execute("DROP TRIGGER interrupt")
            self.assertFalse(retire(path, "portal", self.public, None)["retired"])
            other = retire(path, "other", self.public, None)
            retire(path, "other", self.public, other["confirmation"])
            self.assertTrue(reader.read(1780000000)[0])
            retire(path, "portal", self.public, token)
            with self.assertRaisesRegex(Error, "Retry"):
                team_checkpoints.record(
                    path, reader.checkpoint_namespace(), {first["source"]: (10, None)}, trust=reader.trust
                )
            self.assertEqual(
                team_checkpoints.load(path, reader.checkpoint_namespace(), [first["source"]]), {}
            )
            db.execute("UPDATE metadata SET value='invalid' WHERE key LIKE 'team-retired-%'")
            db.commit()
            self.assertIn("retirement", reader.read(1780000000)[1][0])
            with self.assertRaisesRegex(Error, "retirement"):
                retire(path, "portal", self.public, token)
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 0)

    def test_checkpoint_survives_restart_and_quarantines_same_revision_forks(self):
        workspace = self.receiver_workspace()
        first = self.publish()
        self.authorize(first)
        self.writer.write("INV-8", "done", "Riley", id=1)
        second = self.publish()
        newest = Path(second["file"])
        data = newest.read_bytes()
        point = self.checkpoint(workspace, self.sam)
        self.assertEqual(point["recorded"][first["source"]][0], 2)
        self.assertEqual(self.checkpoint(workspace, self.sam)["recorded"], {})
        newest.unlink()
        receiver = team.Folder(self.folder, self.trust, self.sam, workspace)
        docs, warnings = receiver.read(1780000000)
        self.assertEqual(docs, [])
        self.assertIn("checkpoint", " ".join(warnings))
        output = self.checkpoint(workspace, self.sam, as_json=False)
        self.assertIn("Recorded 0 team checkpoints", output)
        self.assertIn("No snapshot reaches the trusted checkpoint", output)
        newest.write_bytes(data)
        self.assertEqual(receiver.read(1780000000)[0][0]["revision"], 2)

        envelope = json.loads(data)
        keys = {first["source"]: bytes.fromhex(self.public)}
        header = team_crypto.verify(envelope, "portal", keys)
        altered = team_crypto.open_bundle(
            envelope, header, team_crypto.recipient_key(self.sam), team.MAX_BYTES
        )
        changed = altered["snapshot"]
        changed["issues"][0]["title"] = "Different signed report"
        altered["sha256"] = team.digest(changed)
        signing_key = kits.sealing_key(self.signing)
        altered["signature"] = signing_key.sign(team.signed_scope("portal", changed)).hex()
        newest.write_bytes(
            team.encoded(
                team_crypto.seal(altered, signing_key, team_crypto.recipient_list(self.recipients))
            )
        )
        docs, warnings = receiver.read(1780000000)
        self.assertEqual(docs, [])
        self.assertIn("differs from its stored checkpoint", " ".join(warnings))
        self.assertEqual(self.checkpoint(workspace, self.sam)["recorded"], {first["source"]: [2, None]})
        newest.write_bytes(data)
        self.assertEqual(team.Folder(self.folder, self.trust, self.sam, workspace).read(1780000000)[0], [])

    def test_checkpoint_remembers_exclusion_without_poisoning_another_recipient(self):
        workspace = self.receiver_workspace()
        first = self.publish()
        self.authorize(first)
        self.checkpoint(workspace, self.maya)
        self.recipients.write_text(json.dumps([self.sam_public]))
        second = self.publish()
        self.assertEqual(self.checkpoint(workspace, self.maya)["recorded"], {first["source"]: [2, None]})
        Path(second["file"]).unlink()
        self.assertEqual(team.Folder(self.folder, self.trust, self.maya, workspace).read(1780000000)[0], [])
        self.assertEqual(
            team.Folder(self.folder, self.trust, self.sam, workspace).read(1780000000)[0][0]["revision"], 1
        )
        # Multiple local writers serialize updates without lowering the newest checkpoint.
        prefix = team_checkpoints.namespace("parallel", None)
        source = first["source"]
        with ThreadPoolExecutor(max_workers=2) as cohort:
            futures = [
                cohort.submit(team_checkpoints.record, workspace, prefix, {source: (n, "a" * 64)})
                for n in (8, 3)
            ]
            for future in futures:
                future.result()
        self.assertEqual(team_checkpoints.load(workspace, prefix, [source])[source][0], 8)

    def test_checkpoint_detects_workspace_created_while_reader_runs(self):
        workspace = self.root / "receiver.db"
        self.assertFalse(workspace.exists())
        first = self.publish()
        self.authorize(first)
        receiver = team.Folder(self.folder, self.trust, self.maya, workspace)
        self.assertEqual(receiver.read(1780000000)[0][0]["revision"], 1)
        self.assertFalse(workspace.exists())

        Store(workspace).db.close()
        self.recipients.write_text(json.dumps([self.sam_public]))
        second = self.publish()
        self.assertEqual(self.checkpoint(workspace, self.maya)["recorded"], {first["source"]: [2, None]})
        Path(second["file"]).unlink()
        docs, warnings = receiver.read(1780000000)
        self.assertEqual(docs, [])
        self.assertIn("checkpoint", " ".join(warnings))

        workspace.unlink()
        docs, warnings = receiver.read(1780000000)
        self.assertEqual(docs, [])
        self.assertIn("checkpoints unavailable", " ".join(warnings))

    def test_checkpoint_refuses_invalid_state_without_writing_work_events(self):
        workspace = self.receiver_workspace()
        receipt = self.publish()
        self.authorize(receipt)
        self.checkpoint(workspace, self.sam)
        with closing(Store(workspace, read_only=True).db) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 0)
        with closing(Store(workspace, existing=True).db) as db, db:
            db.execute("UPDATE metadata SET value='[]' WHERE key LIKE 'team-checkpoint-%'")
        docs, warnings = team.Folder(self.folder, self.trust, self.sam, workspace).read(1780000000)
        self.assertEqual(docs, [])
        self.assertIn("checkpoints unavailable", warnings[0])
        with self.assertRaisesRegex(Error, "Review the receiving"):
            self.checkpoint(workspace, self.sam)
        missing = self.root / "missing.db"
        with self.assertRaisesRegex(Error, "existing receiving workspace"):
            self.checkpoint(missing, self.sam)
        self.assertFalse(missing.exists())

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
