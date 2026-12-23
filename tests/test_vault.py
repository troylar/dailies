"""Real SQLCipher with in-memory test key custody. Never contact an OS credential service."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from threading import Thread
from unittest.mock import Mock, patch
from urllib.request import urlopen

from dailies import assistants, cli, vault, web
from dailies.storage import Store
from dailies.tracker import Error


class ProviderSelection(unittest.TestCase):
    def test_backend(self):
        for platform, module in (("linux", "SecretService"), ("darwin", "macOS")):
            with (
                patch.object(vault.sys, "platform", platform),
                patch.object(vault.importlib, "import_module") as load,
            ):
                self.assertIs(vault.backend(), load.return_value.Keyring.return_value)
                load.assert_called_once_with("keyring.backends." + module)


@unittest.skipUnless(find_spec("sqlcipher3"), "Install the SQLCipher test provider on CPython 3.13")
class Vault(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "private.vault"
        self.enterContext(
            patch.dict(
                os.environ,
                DAILIES_DB=str(self.root),
                DAILIES_USER="Sam",
                DAILIES_SESSION="",
                DAILIES_FEATURE="",
            )
        )
        self.keys = {}
        ring = self.enterContext(patch.object(vault, "backend")).return_value
        ring.get_password.side_effect = lambda service, name: self.keys.get(name)
        ring.set_password.side_effect = lambda service, name, secret: self.keys.update({name: secret})
        self.command("vault-create", str(self.root))
        (self.file,) = self.root.glob("*.cipher")

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            cli.main(list(args))
        return output.getvalue()

    def test_round_trip(self):
        self.assertTrue(json.loads(self.command("info", "--json"))["protected"])
        self.assertIn("SQLCipher", self.command("info"))
        self.command("plan", "P-5", "Synthetic example", "--project", "Demo")
        self.command("roadmap", "P-5", "--rank", "200")
        self.command("add", "P-5", "Verify the example")
        self.command("note", "P-5", "**Review**", "--markdown")
        self.assertIn("Synthetic example", self.command("list"))
        with closing(Store(self.root, existing=True).db) as db:
            self.assertEqual(db.execute("PRAGMA temp_store").fetchone(), (2,))
            self.assertEqual(db.execute("PRAGMA cipher_status").fetchone(), ("1",))
            db.execute("BEGIN IMMEDIATE")
            with (
                closing(Store(self.root, existing=True).db) as other,
                self.assertRaisesRegex(vault.driver().OperationalError, "locked"),
            ):
                other.execute("BEGIN IMMEDIATE")
            db.rollback()
            status, _, data = web.view(self.root, "view=work&key=P-5", None, False)
            self.assertEqual(status, 200)
            self.assertEqual(data["issue"]["roadmap"]["rank"], 200)
            self.assertIsNone(data["issue"]["catchup"])
            for file in self.root.iterdir():
                self.assertNotIn(b"Synthetic example", file.read_bytes())
        with closing(sqlite3.connect(self.file)) as plain, self.assertRaises(sqlite3.DatabaseError):
            plain.execute("SELECT * FROM events")
        with self.assertRaisesRegex(Error, "directory itself"):
            Store(self.file)
        with self.assertRaisesRegex(Error, "unavailable"):
            self.command("publish", "P-5", "--output", str(self.root / "report.html"))
        self.assertFalse((self.root / "report.html").exists())
        with self.assertRaisesRegex(Error, "unused"):
            self.command("vault-create", str(self.root))

    def test_launcher_and_unavailable_provider(self):
        self.command("plan", "P", "Synthetic")
        proc = Mock(return_value=Mock(wait=Mock(return_value=0)))
        store = Store(self.root)
        with closing(store.db), patch("shutil.which", return_value="codex"):
            self.assertEqual(
                assistants.launch(store, "P", "codex", "Sam", None, None, None, [], spawn=proc), 0
            )
        env = proc.call_args.kwargs["env"]
        self.assertEqual(env["DAILIES_DB"], str(self.root))
        self.assertNotIn(self.file.name, str(env))
        self.assertNotIn(self.keys[self.file.stem], str(env))
        with patch.object(vault, "backend", side_effect=RuntimeError("provider private detail")):
            with self.assertRaisesRegex(Error, "locked") as caught:
                Store(self.root, existing=True)
            self.assertNotIn("private detail", str(caught.exception))
        with patch.object(vault.importlib, "import_module", side_effect=ImportError):
            with self.assertRaisesRegex(Error, "locked"):
                Store(self.root, read_only=True)

    def test_protected_page(self):
        with web.server(self.root, 0, False) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                # Both pages use the mark to clear themselves when the workspace locks.
                for page in ("", "now"):
                    with urlopen(f"http://127.0.0.1:{server.server_port}/{page}", timeout=5) as response:
                        self.assertIn(b"<html data-protected ", response.read())
                        self.assertEqual(response.headers["Cache-Control"], "no-store")
            finally:
                server.shutdown()
                thread.join()

    def test_locked(self):
        before = self.file.read_bytes()
        original = self.keys.pop(self.file.stem)
        for args in [("list",), ("info",), ("plan", "B", "No fallback")]:
            with self.assertRaisesRegex(Error, "locked"):
                self.command(*args)
        with self.assertRaisesRegex(Error, "locked"):
            web.view(self.root, "view=work", None, False)
        self.keys[self.file.stem] = "1" * 64
        with self.assertRaisesRegex(Error, "locked") as caught:
            self.command("list")
        self.assertNotIn(original, str(caught.exception))
        self.assertEqual(self.file.read_bytes(), before)
        self.keys[self.file.stem] = original
        with closing(Store(self.root).db) as db:
            db.execute("PRAGMA user_version=99")
        with self.assertRaisesRegex(Error, "locked"):
            self.command("list")
        self.file.unlink()
        with self.assertRaisesRegex(Error, "locked"):
            self.command("plan", "B", "Missing")
        self.root.rename(self.root.with_name("retired.vault"))
        with self.assertRaisesRegex(Error, "locked"):
            self.command("list")
        self.assertFalse(self.root.exists())

    def test_withdrawal_restore(self):
        backup = self.root.with_name("before.backup.vault")
        target = self.root.with_name("after.vault")
        with patch.dict(os.environ, HOME=str(self.root.parent)):
            self.command("plan", "A", "Example")
            self.command("note", "A", "Synthetic private note")
            decision = json.loads(self.command("decision", "A", "--add", "Private decision", "--json"))[
                "decision"
            ]
            self.command("backup", str(backup))
            self.command("decision", "A", "--redact", decision)
            uid = json.loads(self.command("withdraw", "A", "--json"))[0]["note"]
            self.command("withdraw", "A", "--note", uid)
            report = json.loads(self.command("withdrawal-checkpoint", "--json"))
            self.assertEqual(report["receipts"], 2)
            rejected = self.root.with_name("mismatch.vault")
            with (
                patch.dict(os.environ, DAILIES_DB=str(rejected)),
                self.assertRaisesRegex(Error, "withdrawal"),
            ):
                self.command("restore", str(backup), "--withdrawal-checkpoint", "0" * 64)
            self.assertFalse(list(rejected.glob("*.cipher")))
            with patch.dict(os.environ, DAILIES_DB=str(target)):
                self.command("restore", str(backup), "--withdrawal-checkpoint", report["checkpoint"])
                output = self.command("timeline", "A", "--json")
                self.assertIn("Withdrawn", self.command("decision", "A", "--show", decision))
                self.assertNotIn("Synthetic private note", output)
                self.assertIn("[Note withdrawn]", output)

    def test_retirement_survives_encrypted_restore(self):
        backup = self.root.with_name("daily.backup.vault")
        target = self.root.with_name("restored.vault")
        args = ("team-retire", "--exchange", "portal", "--public-key", "ab" * 32, "--json")
        old = self.root.with_name("old.backup.vault")
        self.command("backup", str(old))
        confirm = json.loads(self.command(*args))["confirmation"]
        self.command(*args, "--confirm", confirm)
        records = self.root.with_name("decisions")
        pin = json.loads(self.command("retirement-checkpoint", "--save", str(records), "--json"))[
            "checkpoint"
        ]
        self.command("backup", str(backup))
        with patch.dict(os.environ, DAILIES_DB=str(self.root.with_name("stale.vault"))):
            with self.assertRaisesRegex(Error, "Encrypted copy failed"):
                self.command("restore", str(old), "--retirement-checkpoint", pin)
            self.assertFalse(list(self.root.with_name("stale.vault").glob("*.cipher")))
        with patch.dict(os.environ, DAILIES_DB=str(target)):
            self.command("restore", str(backup), "--retirement-checkpoint", pin)
            self.assertTrue(json.loads(self.command(*args))["retired"])

        with patch.dict(os.environ, DAILIES_DB=str(self.root.with_name("rebuilt.vault"))):
            self.command(
                "restore", str(old), "--retirement-checkpoint", pin, "--retirement-records", str(records)
            )
            self.assertTrue(json.loads(self.command(*args))["retired"])

    def test_grant_restore(self):
        from dailies import team_batches

        def checkpoint():
            return json.loads(self.command("grant-checkpoint", "--json"))

        old = self.root.with_name("before.backup.vault")
        current = self.root.with_name("after.backup.vault")
        empty = checkpoint()
        self.command("backup", str(old))
        rows = [(c * 64, 1, "f" * 64, 0, None) for c in ("b", "a")]
        with closing(Store(self.root).db) as db, db:
            team_batches.tables(db)
            db.executemany("INSERT INTO progress_streams VALUES (?,?,?,?,?)", rows)
        pin = checkpoint()
        self.assertEqual((pin["publishers"], pin["receivers"]), (0, 2))
        self.assertNotEqual(pin, empty)
        self.assertIn(pin["checkpoint"], self.command("grant-checkpoint"))
        with closing(Store(self.root).db) as db, db:
            db.execute("DELETE FROM progress_streams")
            db.executemany("INSERT INTO progress_streams VALUES (?,?,?,?,?)", reversed(rows))
            db.execute("UPDATE progress_streams SET cursor=3,dispute=4")
        self.assertEqual(pin, checkpoint())
        with closing(Store(self.root).db) as db, db:
            db.execute("UPDATE progress_streams SET grant_hash=?", ("e" * 64,))
        changed = checkpoint()
        self.assertNotEqual(pin, changed)
        self.command("backup", str(current))
        for i, path in enumerate((old, current)):
            rejected = self.root.with_name(f"reject-{i}.vault")
            with (
                patch.dict(os.environ, DAILIES_DB=str(rejected)),
                self.assertRaisesRegex(Error, "Encrypted copy failed"),
            ):
                self.command("restore", str(path), "--grant-checkpoint", pin["checkpoint"])
            self.assertFalse(list(rejected.glob("*.cipher")))
        with patch.dict(os.environ, DAILIES_DB=str(self.root.with_name("fresh.vault"))):
            self.command("restore", str(current), "--grant-checkpoint", changed["checkpoint"])
            self.assertEqual(checkpoint(), changed)
        with closing(Store(self.root).db) as db, db:
            db.execute("UPDATE progress_streams SET epoch=0")
        with self.assertRaisesRegex(Error, "Invalid local stream grant record"):
            checkpoint()

    def test_stream_recovery(self):
        from dailies import team_batches, team_progress
        from tests import test_team_batches

        t = test_team_batches.Batches()
        self.addCleanup(t.doCleanups)
        t.setUp()

        def accept(doc):
            with closing(Store(self.root).db) as db:
                return team_batches.receive(db, t.grant, t.receiver, t.seal(doc))

        def pin():
            return json.loads(self.command("grant-checkpoint", "--include-streams", "--json"))["checkpoint"]

        def backup(name):
            path = self.root.with_name(name + ".backup.vault")
            return path, json.loads(self.command("backup", str(path), "--json"))["backup_id"]

        accept(t.one)
        accept(t.two)
        before = pin()
        old, old_id = backup("before")
        self.assertEqual(accept(t.batch(2, t.one, done=0))["status"], "conflict")
        latest = pin()
        self.assertNotEqual(latest, before)
        current, current_id = backup("after")
        check = ("--grant-checkpoint", latest)
        with patch.dict(os.environ, DAILIES_DB=str(old)):
            with self.assertRaisesRegex(Error, "independent grant checkpoint"):
                self.command("storage-check", "--backup-id", old_id, *check)
        failed = self.root.with_name("rejected.vault")
        with patch.dict(os.environ, DAILIES_DB=str(failed)):
            with self.assertRaisesRegex(Error, "Encrypted copy failed"):
                self.command("restore", str(old), "--backup-id", old_id, *check)
            self.assertFalse(list(failed.glob("*.cipher")))
        with patch.dict(os.environ, DAILIES_DB=str(current)):
            self.assertTrue(
                json.loads(self.command("storage-check", "--backup-id", current_id, *check, "--json"))[
                    "grant_checkpoint_matches"
                ]
            )
        target = self.root.with_name("replacement.vault")
        with patch.dict(os.environ, DAILIES_DB=str(target)):
            self.command("restore", str(current), "--backup-id", current_id, *check)
            self.assertEqual(pin(), latest)
            with closing(Store(target).db) as db:
                result = team_progress.snapshot(db, t.grant, t.receiver[2])
                self.assertEqual(result["status"], "conflict")
                self.assertEqual((result["cursor"], result["dispute"]), (1, 2))
                self.assertEqual([item["seq"] for item in result["items"]], [1])
                dependency = team_progress.snapshot(
                    db, t.grant, t.receiver[2], dependency=["LOCAL", "target", t.grant["stream"], "P-9"]
                )
                self.assertEqual(
                    dependency, dict(schema=team_progress.DEPENDENCY, status="conflict", batch=2)
                )

    def test_queue_checkpoint(self):
        from dailies import team_batches

        archive = self.root.with_name("queue.backup.vault")
        args = ("grant-checkpoint", "--include-outbox", "--json")
        scope = "a" * 64
        with closing(Store(self.root).db) as db, db:
            team_batches.publisher_tables(db)
            db.execute("INSERT INTO progress_grants VALUES (?,?,?)", (scope, 1, "b" * 64))
            db.execute("INSERT INTO progress_outbox VALUES (?,?,?,?)", (scope, 1, "c" * 64, b"one"))
        saved = json.loads(self.command(*args))["checkpoint"]
        backup_id = json.loads(self.command("backup", str(archive), "--json"))["backup_id"]
        with closing(Store(self.root).db) as db, db:
            db.execute("INSERT INTO progress_outbox VALUES (?,?,?,?)", (scope, 2, "d" * 64, b"two"))
        later = json.loads(self.command(*args))["checkpoint"]
        (snapshot,) = archive.glob("*.snapshot")
        original = snapshot.read_bytes()
        flags = ("--backup-id", backup_id, "--grant-checkpoint")
        with patch.dict(os.environ, DAILIES_DB=str(archive)):
            with self.assertRaisesRegex(Error, "independent grant checkpoint"):
                self.command("storage-check", *flags, later)
            checked = self.command("storage-check", *flags, saved, "--json")
            self.assertTrue(json.loads(checked)["grant_checkpoint_matches"])
            self.assertNotIn(saved, checked)
        with patch.dict(os.environ, DAILIES_DB=str(self.root.with_name("wrong.vault"))):
            with self.assertRaisesRegex(Error, "Encrypted copy failed"):
                self.command("restore", str(archive), *flags, later)
            self.assertFalse(list(self.root.with_name("wrong.vault").glob("*.cipher")))
            self.assertEqual(snapshot.read_bytes(), original)
        with patch.dict(os.environ, DAILIES_DB=str(self.root.with_name("match.vault"))):
            self.command("restore", str(archive), *flags, saved)
            self.assertEqual(json.loads(self.command(*args))["checkpoint"], saved)

    def test_offline_archive_check(self):
        from dailies import readiness

        backup = self.root.with_name("offline.backup.vault")
        self.command("plan", "A", "Private marker")
        checkpoint = json.loads(self.command("grant-checkpoint", "--json"))["checkpoint"]
        check = ("--grant-checkpoint", checkpoint)
        with self.assertRaisesRegex(Error, "--backup-id"):
            self.command("storage-check", *check)
        saved = json.loads(self.command("backup", str(backup), "--json"))["backup_id"]
        args = ("storage-check", "--backup-id", saved)
        with self.assertRaisesRegex(Error, "offline"):
            self.command(*args)
        (file,) = backup.glob("*.snapshot")
        original = file.read_bytes()
        keys = self.keys.copy()
        with patch.dict(os.environ, DAILIES_DB=str(backup)):
            text = self.command(*args)
            self.assertIn("ID matched", text)
            self.assertIn("independent recovery remain unverified", text)
            output = self.command(*args, "--json")
            result = json.loads(output)
            self.assertTrue(result["backup_id_matches"])
            self.assertNotIn("grant_checkpoint_matches", result)
            checked = self.command(*args, *check, "--json")
            self.assertTrue(json.loads(checked)["grant_checkpoint_matches"])
            self.assertFalse(json.loads(checked)["ready"])
            self.assertIn("Stream grant checkpoint matched", self.command(*args, *check))
            for secret in (checkpoint, saved, keys[saved], str(backup), "Private marker"):
                self.assertNotIn(secret, checked)
            with self.assertRaisesRegex(Error, "independent grant checkpoint"):
                self.command(*args, "--grant-checkpoint", "0" * 64, "--json")
            self.assertFalse(result["ready"])
            for value in (saved, keys[saved], str(backup), "Private marker"):
                self.assertNotIn(value, text + output)
            self.assertEqual(list(backup.iterdir()), [file])
            self.assertEqual(file.read_bytes(), original)
            self.assertEqual(self.keys, keys)
            with self.assertRaisesRegex(Error, "check failed"):
                self.command("storage-check", "--backup-id", "different")
            side = Path(str(file) + "-wal")
            side.touch()
            with self.assertRaisesRegex(Error, "check failed"):
                self.command(*args)
            side.unlink()
            self.keys.pop(saved)
            with self.assertRaisesRegex(Error, "check failed"):
                self.command(*args)
            self.keys.update(keys)
            with patch.object(
                readiness, "inventory", side_effect=[(file.stat(), {}), (file.stat(), {"-shm": 1})]
            ):
                with self.assertRaisesRegex(Error, "check failed"):
                    self.command(*args)
            damaged = bytearray(original)
            damaged[-1] ^= 1
            file.write_bytes(damaged)
            with self.assertRaisesRegex(Error, "check failed"):
                self.command(*args)
            self.assertEqual(file.read_bytes(), damaged)

    def test_backup_identity_before_restore(self):
        first = self.root.with_name("first.backup.vault")
        latest = self.root.with_name("latest.backup.vault")
        target = self.root.with_name("recovered.vault")
        self.command("plan", "A", "Original")
        first_id = json.loads(self.command("backup", str(first), "--json"))["backup_id"]
        self.command("plan", "B", "Later work")
        latest_id = json.loads(self.command("backup", str(latest), "--json"))["backup_id"]
        self.assertNotEqual(first_id, latest_id)
        self.assertRegex(latest_id, "^[0-9a-f]{32}$")
        keys = dict(self.keys)
        with patch.dict(os.environ, DAILIES_DB=str(target)):
            for incorrect in (first_id, "malformed"):
                with self.assertRaisesRegex(Error, "backup ID"):
                    self.command("restore", str(latest), "--backup-id", incorrect)
                self.assertFalse(target.exists())
                self.assertEqual(self.keys, keys)
            del self.keys[latest_id]
            with self.assertRaisesRegex(Error, "Encrypted copy failed"):
                self.command("restore", str(latest), "--backup-id", latest_id)
            self.assertFalse(target.exists())
            self.keys.update(keys)
            receipt = self.command("restore", str(latest), "--backup-id", latest_id, "--json")
            self.assertEqual(json.loads(receipt)["backup_id"], latest_id)
            self.assertIn("Later work", self.command("list"))
        with patch.dict(os.environ, DAILIES_DB=str(target.with_suffix(".db"))):
            with self.assertRaisesRegex(Error, "protected"):
                self.command("restore", "plain.db", "--backup-id", latest_id)
            self.assertFalse(target.with_suffix(".db").exists())

    def test_capture_recovery_checkpoints_before_archive_publication(self):
        backup = self.root.with_name("copy.backup.vault")
        saved = json.loads(self.command("backup", str(backup), "--include-checkpoints", "--json"))
        args = []
        for name in ("grant", "retirement", "withdrawal"):
            flags = ["--include-streams"] if name == "grant" else []
            expected = json.loads(self.command(name + "-checkpoint", *flags, "--json"))
            self.assertEqual(saved[name + "_checkpoint"], expected["checkpoint"])
            args.extend(["--" + name + "-checkpoint", expected["checkpoint"]])
        with patch.dict(os.environ, DAILIES_DB=str(self.root.with_name("verified.vault"))):
            self.command("restore", str(backup), "--backup-id", saved["backup_id"], *args)
        failed = self.root.with_name("failed.backup.vault")
        with patch("dailies.recovery.backup_checkpoints", side_effect=Error("private detail")):
            with self.assertRaisesRegex(Error, "Encrypted copy failed"):
                self.command("backup", str(failed), "--include-checkpoints")
        self.assertFalse(list(failed.glob("*.snapshot")))

    def test_encrypted_backup(self):
        backup = self.root.with_name("daily.backup.vault")
        target = self.root.with_name("restored.vault")
        self.command("plan", "A", "Synthetic marker", "--project", "Example")
        self.command("roadmap", "A", "--rank", "150")
        self.command("decision", "A", "--add", "Original decision")
        self.command("project", "repo", "Example", "--add", "--remote", "https://github.com/example/portal")
        identity = [
            self.command("project", "show", "Example", "--json"),
            json.loads(self.command("show", "A", "--json"))["issue_id"],
        ]
        with closing(Store(self.root).db) as writer:
            writer.execute("DELETE FROM summaries")
            writer.commit()
            result = json.loads(self.command("backup", str(backup), "--json"))
            self.assertTrue(result["protected"])
            self.assertEqual(writer.execute("SELECT count(*) FROM summaries").fetchone(), (0,))
        (archive,) = backup.glob("*.snapshot")
        saved = archive.read_bytes()
        self.assertNotIn(b"Synthetic marker", saved)
        with self.assertRaisesRegex(Error, "before opening"):
            Store(backup)
        with self.assertRaisesRegex(Error, "unused"):
            self.command("backup", str(backup))
        with self.assertRaisesRegex(Error, "Plaintext"):
            self.command("backup", str(self.root.with_name("file.db")))
        self.keys.pop(self.file.stem)
        with patch.dict(os.environ, DAILIES_DB=str(target)):
            self.command("restore", str(backup))
            self.assertIn("Synthetic marker", self.command("list"))
            self.assertIn("Original decision", self.command("decision", "A"))
            self.assertIn("150", self.command("show", "A", "--json"))
            self.assertEqual(self.command("project", "show", "Example", "--json"), identity[0])
            self.assertEqual(json.loads(self.command("show", "A", "--json"))["issue_id"], identity[1])
            self.assertEqual(len(set(self.keys.values())), 2)
            with self.assertRaisesRegex(Error, "unused"):
                self.command("restore", str(backup))
        self.assertEqual(archive.read_bytes(), saved)
        self.keys[archive.stem] = "0" * 64
        bad = self.root.with_name("failed.vault")
        with patch.dict(os.environ, DAILIES_DB=str(bad)):
            with self.assertRaisesRegex(Error, "Encrypted copy failed"):
                self.command("restore", str(backup))
            self.assertEqual(list(bad.glob("*.cipher")), [])
            with self.assertRaisesRegex(Error, "locked"):
                self.command("list")

    def test_interrupted_copy_and_concurrent_writer(self):
        from dailies import protected_copy

        self.command("plan", "A", "Before write")
        backup = self.root.with_name("first.backup.vault")
        with (
            patch.object(protected_copy.os, "rename", side_effect=OSError("disk full")),
            self.assertRaisesRegex(Error, "copy failed"),
        ):
            self.command("backup", str(backup))
        self.assertFalse(list(backup.glob("*.snapshot")))
        self.assertIn("Before write", self.command("list"))
        snapshot = self.root.with_name("second.backup.vault")
        actual = protected_copy.fingerprint

        def capture(db, schema):
            digest = actual(db, schema)
            if schema == "original":
                self.command("plan", "B", "Concurrent write")
            return digest

        with patch.object(protected_copy, "fingerprint", capture):
            self.command("backup", str(snapshot))
        self.assertIn("Concurrent write", self.command("list"))
        with patch.dict(os.environ, DAILIES_DB=str(self.root.with_name("snapshot.vault"))):
            self.command("restore", str(snapshot))
            self.assertIn("Before write", self.command("list"))
            self.assertNotIn("Concurrent write", self.command("list"))
        (archive,) = snapshot.glob("*.snapshot")
        data = bytearray(archive.read_bytes())
        data[100] ^= 1
        archive.write_bytes(data)
        with patch.dict(os.environ, DAILIES_DB=str(self.root.with_name("tampered.vault"))):
            with self.assertRaisesRegex(Error, "copy failed"):
                self.command("restore", str(snapshot))

    def test_import(self):
        from dailies import (
            dashboards,
            hook_scope,
            inbox,
            live_tools,
            projects,
            recovery,
            sharing,
            status_updates,
            vault_import,
        )

        path = self.root.with_name("old.db")
        source = self.root.with_name("legacy.db")
        archive = self.root.with_name("original.backup.vault")
        target = self.root.with_name("restored.vault")
        old = Store(path)
        with closing(old.db):
            dashboards.change(
                old.db,
                "Sam",
                old.clock(),
                dict(
                    id="local",
                    op="save",
                    base=0,
                    definition=dict(
                        version=1,
                        order="recent",
                        title="Check project",
                        scope={"projects": ["Example"]},
                        widgets=["progress"],
                    ),
                ),
            )
            inbox.update(old.db, "Sam", old.clock(), dict(op="profile", revision=0, zone="Asia/Manila"))
            old.write("X", "plan", "Sam", title="Legacy synthetic", project="Example", refs=["demo/app#1"])
            old.write("X", "decision", "Sam", add="Example decision")
            projects.link(old, "Example", "Sam", "github.com/example/portal", "/work/portal")
            report = dict(
                version=1,
                id="1",
                kind="commit",
                source="git",
                actor="Sam",
                repository="github.com/example/portal",
                issue_key="X",
                happened_at="2026-01-05T09:00:00Z",
                data=dict(commit="a" * 40, subject="Save drafts"),
            )
            status_updates.apply(old, report, "Sam")
            check = dict(report, id="2", kind="source_check", source="jira", data=dict(result="complete"))
            del check["issue_key"]
            status_updates.apply(old, check, "Sam")
            project = projects.find(old.db, "Example")
            sample = self.root / "sample.txt"
            sample.write_text("Example evidence")
            original = old.write("X", "attach", "Sam", add=str(sample))[0]["payload"]["attachment"]
            old.write(
                "X",
                "thread",
                "Sam",
                user="Sam",
                op="new",
                target="Review",
                text="Verify evidence",
                file=original,
            )
            old.write("X", "attach", "Sam", pin=original, reason="Reviewed")
            sample.write_text("Updated evidence")
            old.write("X", "attach", "Sam", add=str(sample), base=original)
            old.write("X", "add", "Sam", name="Review")
            old.write("X", "wait", "Sam", id=1, on="Sam", detail="Approve the example")
            with old.db:
                sharing.pause(old, "incident", "Sam")
            old.checkpoint("example", "[null, null, []]")
            with redirect_stdout(io.StringIO()):
                sharing.command(old, "Sam", "pause", None, True, hook="example")
            hook_scope.ensure_table(old.db)
            hook_scope.ensure_acceptances(old.db)
            live_tools.ensure_tables(old.db)
            live_tools.ensure_receipts(old.db)
            with self.assertRaisesRegex(Error, "offline"):
                self.command("vault-import", str(path), str(archive))
            recovery.snapshot(path, source)
        before = source.read_bytes()
        result = json.loads(self.command("vault-import", str(source), str(archive), "--json"))
        self.assertTrue(result["protected"])
        with patch.dict(os.environ, DAILIES_DB=str(target)):
            receipt = self.command("restore", str(archive), "--backup-id", result["backup_id"])
            self.assertIn(result["backup_id"], receipt)
            self.assertIn("disabled", self.command("sharing", "status"))
            hook = json.loads(self.command("sharing", "status", "--hook", "example", "--json"))
            self.assertEqual((hook["publication"], hook["active"]), ("disabled", 1))
            with self.assertRaisesRegex(Error, "Protected"):
                self.command("sharing", "pause")
            self.assertIn("Approve the example", self.command("show", "X"))
            self.assertIn("Example decision", self.command("decision", "X"))
            self.assertIn("latest aaaaaaa · Save drafts", self.command("show", "X"))
            self.assertEqual(json.loads(self.command("project", "show", "Example", "--json")), project)
            self.assertIn("Check project", self.command("views", "local", "--user", "Sam"))
            with patch.dict(os.environ, DAILIES_USER="Sam"):
                self.assertNotIn("template", web.view(target, "view=views&id=local", None, False)[2])
                group = web.view(target, "view=views&id=local&remaining=1", None, False)[2]
                self.assertNotIn("template", group)
                self.assertEqual([m["key"] for m in group["members"]], ["X"])
                self.assertIn("local · layout v1", self.command("rollup", "--dashboard", "local"))
            with self.assertRaises(Error):
                self.command("views", "local", "--user", "Sam", "--share")
            self.assertIn("Asia/Manila", self.command("inbox", "--user", "Sam", "--json"))
            self.assertIn("Verify evidence", self.command("thread", "X"))
            item, previous = json.loads(self.command("attach", "X", "--json"))
            self.assertEqual(item["parents"], [original])
            self.assertEqual(previous["pin"]["reason"], "Reviewed")
            self.assertNotIn("pin", item)
            comparison = self.command("attach", "X", "--compare", original, item["id"], "--json")
            self.assertIsNone(json.loads(comparison)["diff"])
            self.assertNotIn("Updated evidence", comparison)
            self.assertEqual(item["name"], "sample.txt")
            with self.assertRaisesRegex(Error, "protected workspace"):
                self.command("attach", "X", "--get", item["id"], "--output", str(sample))
            self.assertIn("demo/app#1", self.command("show", "X", "--json"))
        self.assertEqual(source.read_bytes(), before)
        with self.assertRaisesRegex(Error, "unused"):
            vault_import.convert(source, archive)
        failed = self.root.with_name("rejected.backup.vault")
        with closing(sqlite3.connect(source)) as db:
            db.execute("CREATE TABLE unknown_item(id INTEGER)")
        with self.assertRaisesRegex(Error, "Conversion stopped"):
            vault_import.convert(source, failed)
        self.assertFalse(list(failed.glob("*.snapshot")))

    def test_publisher_outbox_conversion(self):
        from dailies import protected_copy, recovery, sharing, team_batches, vault_import

        path = self.root.with_name("publisher.db")
        source = self.root.with_name("offline.db")
        archive = self.root.with_name("publisher.backup.vault")
        target = self.root.with_name("publisher.vault")
        grant = ("stream", 3, "grant digest")
        queued = [("stream", i, str(i), bytes([0, i, 255])) for i in (1, 2)]
        with closing(Store(path).db) as db:
            with db:
                team_batches.publisher_tables(db)
                db.execute("INSERT INTO progress_grants VALUES (?,?,?)", grant)
                db.executemany("INSERT INTO progress_outbox VALUES (?,?,?,?)", queued)
            recovery.snapshot(path, source)
        before = source.read_bytes()
        vault_import.convert(source, archive)
        protected_copy.transfer(archive, target, True)
        with closing((store := Store(target, read_only=True)).db) as db:
            self.assertEqual(db.execute("SELECT * FROM progress_grants").fetchall(), [grant])
            self.assertEqual(
                db.execute("SELECT * FROM progress_outbox ORDER BY position").fetchall(), queued
            )
            with self.assertRaises(Error):
                sharing.permit(store)
        self.assertEqual(source.read_bytes(), before)
        for i, sql in enumerate(
            ("ALTER TABLE progress_outbox ADD COLUMN extra TEXT", "DROP TABLE progress_outbox")
        ):
            with self.subTest(sql=sql):
                with closing(sqlite3.connect(source)) as db:
                    db.execute(sql)
                rejected = self.root.with_name(f"invalid-{i}.backup.vault")
                with self.assertRaisesRegex(Error, "Conversion stopped"):
                    vault_import.convert(source, rejected)
                self.assertFalse(list(rejected.glob("*.snapshot")))

    def test_import_checks_index_definitions_before_publication(self):
        from dailies import recovery, vault_import

        path = self.root.with_name("old.db")
        source = self.root.with_name("legacy.db")
        with closing(Store(path).db):
            recovery.snapshot(path, source)
        with closing(sqlite3.connect(source)) as db:
            db.execute("DROP INDEX by_parent")
        vault_import.convert(source, self.root.with_name("legacy.backup.vault"))
        for name in ("extra_index", "by_parent"):
            with self.subTest(name=name):
                with closing(sqlite3.connect(source)) as db:
                    db.execute(f"CREATE INDEX {name} ON events(seq)")
                before = source.read_bytes()
                destination = self.root.with_name(f"{name}.backup.vault")
                with self.assertRaisesRegex(Error, "Conversion stopped"):
                    vault_import.convert(source, destination)
                self.assertFalse(list(destination.glob("*.snapshot")))
                self.assertEqual(source.read_bytes(), before)
                with closing(sqlite3.connect(source)) as db:
                    db.execute(f"DROP INDEX {name}")

    def test_minimal_import(self):
        from dailies import recovery, vault_import

        path = self.root.with_name("old.db")
        source = self.root.with_name("legacy.db")
        archive = self.root.with_name("original.backup.vault")
        with closing(Store(path).db):
            recovery.snapshot(path, source)
        with patch("dailies.vault_import.copy", side_effect=OSError("interrupted")):
            with self.assertRaisesRegex(Error, "Conversion stopped"):
                vault_import.convert(source, archive)
        vault_import.convert(source, archive)

    def test_publication_boundary(self):
        from dailies import protected_copy, recovery

        backup = self.root.with_name("day.backup.vault")
        self.command("plan", "EXAMPLE", "Known state")
        self.command("backup", str(backup))
        (archive,) = backup.glob("*.snapshot")
        before = archive.read_bytes()
        destination = self.root.with_name("fresh.vault")
        publish = protected_copy.publish

        def interrupt(staged, final):
            publish(staged, final)
            raise KeyboardInterrupt

        with patch.object(protected_copy, "publish", interrupt), self.assertRaises(KeyboardInterrupt):
            recovery.snapshot(backup, destination, restore=True)
        (final,) = destination.iterdir()
        self.assertEqual(final.stat().st_nlink, 1)
        with patch.dict(os.environ, DAILIES_DB=str(destination)):
            self.assertIn("Known state", self.command("list"))
        with self.assertRaisesRegex(Error, "locked"):
            publish(final, archive)
        self.assertEqual(archive.read_bytes(), before)
