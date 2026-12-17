"""Rehearse recovery in a private synthetic publisher with an independent checkpoint."""

import os
import sqlite3
import unittest
import uuid
from contextlib import closing
from unittest.mock import patch

from dailies import publisher_recovery as recovery
from dailies.tracker import Error
from tests import test_team_suspension
from tests.test_team_blocks import block, command


class PublisherRecovery(unittest.TestCase):
    def setUp(self):
        self.s = test_team_suspension.Suspension()
        self.addCleanup(self.s.doCleanups)
        self.s.setUp()
        self.t = self.s.t
        self.old = self.t.root / "backup.db"
        self.target = self.t.root / "restored.db"
        self.records = self.t.root / "blocked"
        self.blocks = ["--recipient-blocks", str(self.records)]
        self.disabled = ["--disabled-grant", str(self.s.disabled)]
        self.export = ["grant-checkpoint", "--save-blocks", str(self.records)]

    def suspend(self, unused=False):
        token = self.s.run_command(unused=unused)["confirmation"]
        self.s.run_command(token, unused=unused)

    def backup(self):
        command("backup", str(self.old))
        self.original = self.old.read_bytes()

    def restore(self, *args):
        with patch.dict(os.environ, DAILIES_DB=str(self.target)):
            command("restore", str(self.old), *args)
        self.assertEqual(self.old.read_bytes(), self.original)

    def refuse(self, message, *args):
        with self.assertRaisesRegex(Error, message):
            self.restore(*args)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.old.read_bytes(), self.original)

    def test_recover_both_without_reopening_publication(self):
        self.t.send()
        self.backup()
        self.suspend()
        block(self.t.db, self.t.local["recipient"])
        latest = command(*self.export)
        pin = ["--grant-checkpoint", latest["checkpoint"]]
        for partial in ([], self.blocks, self.disabled):
            self.refuse("checkpoint mismatch", *pin, *partial)
        self.restore(*pin, *self.blocks, *self.disabled)
        with closing(sqlite3.connect(self.target)) as recovered:
            for query in ("SELECT * FROM events", "SELECT * FROM progress_outbox"):
                self.assertEqual(recovered.execute(query).fetchall(), self.t.conn.execute(query).fetchall())
        with patch.dict(os.environ, DAILIES_DB=str(self.target)):
            self.assertEqual(command("grant-checkpoint"), latest)
            pause = command("sharing", "status")["pauses"][0]["id"]
            command("sharing", "resume", pause, text=True)
            with self.assertRaisesRegex(Error, "key blocked"):
                self.t.send("--replay", "1")
        self.assertEqual(command("grant-checkpoint"), latest)

    def test_before_first_send_and_idempotence(self):
        self.backup()
        self.suspend(unused=True)
        pin = command(*self.export)["checkpoint"]
        self.restore("--grant-checkpoint", pin, *self.blocks, *self.disabled)
        self.old = self.target
        self.original = self.old.read_bytes()
        self.target = self.t.root / "second.db"
        self.restore("--grant-checkpoint", pin, *self.blocks, *self.disabled)
        with patch.dict(os.environ, DAILIES_DB=str(self.target)):
            self.assertEqual(command("grant-checkpoint")["checkpoint"], pin)

    def test_invalid_grant_decisions(self):
        self.suspend(unused=True)
        self.backup()
        pin = ["--grant-checkpoint", command("grant-checkpoint")["checkpoint"]]
        self.refuse("with restore and --grant-checkpoint", *self.disabled)
        self.refuse("disabled grants", *pin, "--disabled-grant", str(self.t.grant))
        self.refuse("one disabled", *pin, *self.disabled, *self.disabled)
        with patch.object(recovery, "MAX_GRANTS", 0):
            self.refuse("Too many", *pin, *self.disabled)
        self.s.propose(source=str(uuid.uuid4()))
        self.refuse("disabled grants", *pin, *self.disabled)
        self.s.propose(epoch=1)
        self.refuse("stale", *pin, *self.disabled)

    def test_partial_publisher(self):
        self.t.send()
        self.t.conn.execute("DROP TABLE progress_outbox")
        self.backup()
        self.refuse("Incomplete publisher", "--grant-checkpoint", "a" * 64, *self.disabled)

    def test_export_boundaries_and_no_rollback(self):
        block(self.t.db, self.t.local["recipient"])
        self.backup()
        pin = ["--grant-checkpoint", command(*self.export)["checkpoint"]]
        data = self.records.read_bytes()
        if os.name == "posix":
            self.assertEqual(self.records.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            command(*self.export)
        self.assertEqual(self.records.read_bytes(), data)
        with patch.object(recovery, "MAX_BLOCKS", 0):
            with self.assertRaisesRegex(Error, "Too many"):
                command(*self.export)
            self.refuse("too large", *pin, *self.blocks)
        for bad in (b"", data[:-1], data[:-65], data + data[-65:], recovery.header("another") + data[-65:]):
            self.records.write_bytes(bad)
            self.refuse("Invalid recipient", *pin, *self.blocks)
        self.records.write_bytes(data)
        self.refuse("checkpoint mismatch", "--grant-checkpoint", "f" * 64, *self.blocks)
        self.target = self.t.root / "other.vault"
        self.refuse("regular workspace", *pin, *self.blocks)
        with patch.dict(os.environ, DAILIES_DB=str(self.target)):
            with self.assertRaisesRegex(Error, "regular publisher"):
                command(*self.export)

    def test_queue_position_changes_without_a_grant_change(self):
        args = ("grant-checkpoint", "--include-outbox")
        empty = command(*args)
        self.assertEqual(empty["queued_batches"], 0)
        self.assertRegex(empty["checkpoint"], "^outbox-v1:[a-f0-9]{64}$")
        self.t.send()
        self.backup()
        first = command(*args)
        grants = command("grant-checkpoint")
        self.assertNotIn("queued_batches", grants)
        self.t.send()
        latest = command(*args)
        self.assertEqual((first["queued_batches"], latest["queued_batches"]), (1, 2))
        self.assertEqual(command("grant-checkpoint"), grants)
        self.assertNotEqual(first["checkpoint"], latest["checkpoint"])
        for pin in [latest["checkpoint"], first["checkpoint"][10:], "outbox-v1:", "outbox-v2:bad"]:
            self.refuse("checkpoint mismatch", "--grant-checkpoint", pin)
        self.restore("--grant-checkpoint", first["checkpoint"])
        with patch.dict(os.environ, DAILIES_DB=str(self.target)):
            self.assertTrue(command("sharing", "status")["pauses"])
            self.assertEqual(command(*args), first)

    def test_ordered_queue_changes(self):
        from dailies import team_batches

        args = ("grant-checkpoint", "--include-outbox")
        self.t.send()
        self.t.send()
        db = self.t.conn
        with db:
            db.execute("INSERT INTO progress_grants VALUES (?,?,?)", ("e" * 64, 1, "f" * 64))
            db.execute("INSERT INTO progress_outbox VALUES (?,?,?,?)", ("e" * 64, 1, "1" * 64, b"other"))
        saved = command(*args)
        self.assertEqual(saved["queued_batches"], 3)
        self.assertNotIn("other", command(*args, text=True))
        with db:
            db.execute("UPDATE progress_outbox SET payload=? WHERE position=2", (b"changed",))
        self.assertNotEqual(command(*args), saved)
        self.backup()
        self.refuse("checkpoint mismatch", "--grant-checkpoint", saved["checkpoint"])
        changed = command(*args)
        with db:
            db.execute("UPDATE progress_outbox SET digest=? WHERE position=2", ("0" * 64,))
        self.assertNotEqual(command(*args), changed)
        for column, value in [
            ("scope", "orphan"),
            ("position", 4),
            ("position", 2.5),
            ("digest", "bad"),
            ("payload", "text"),
            ("payload", b""),
            ("payload", bytes(team_batches.MAX_BATCH + 1)),
        ]:
            with self.subTest(column=column, value_type=type(value)):
                with db:
                    db.execute(f"UPDATE progress_outbox SET {column}=? WHERE position=2", (value,))
                with self.assertRaisesRegex(Error, "Invalid local publisher queue"):
                    command(*args, "--save-blocks", str(self.records))
                self.assertFalse(self.records.exists())
                with db:
                    db.execute("DELETE FROM progress_outbox WHERE position!=1")
                    db.execute(
                        "INSERT INTO progress_outbox SELECT scope,2,digest,payload FROM progress_outbox WHERE scope!=?",
                        ("e" * 64,),
                    )
        with patch.object(team_batches, "MAX_BATCHES", 1):
            with self.assertRaisesRegex(Error, "Invalid local publisher queue"):
                command(*args)
        db.execute("DROP TABLE progress_grants")
        with self.assertRaisesRegex(Error, "Incomplete publisher"):
            command(*args)
