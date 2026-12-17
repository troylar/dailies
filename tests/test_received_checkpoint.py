"""Synthetic, isolated checks for ordered receiver snapshots."""

import io
import os
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

from dailies import team_batches, team_checkpoints
from dailies.tracker import Error
from tests import test_team_batches
from tests.test_team_blocks import command


class ReceivedCheckpoint(unittest.TestCase):
    def setUp(self):
        self.t = t = test_team_batches.Batches()
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.enterContext(patch.dict(os.environ, DAILIES_DB=str(t.root / "testing.db")))

    def snapshot(self):
        return command("grant-checkpoint", "--include-streams")

    def test_gap_duplicate_and_dispute(self):
        t = self.t
        empty = self.snapshot()
        self.assertRegex(empty["checkpoint"], "^streams-v1:[a-f0-9]{64}$")
        self.assertEqual((empty["received_batches"], empty["queued_batches"]), (0, 0))
        t.accept(t.one)
        first = self.snapshot()
        default = command("grant-checkpoint")
        outbound = command("grant-checkpoint", "--include-outbox")
        self.assertNotIn("received_batches", outbound)
        t.accept(t.three)
        gap = self.snapshot()
        self.assertEqual(gap["received_batches"], 2)
        t.accept(t.three)
        self.assertEqual(self.snapshot(), gap)
        t.accept(t.two)
        current = self.snapshot()
        self.assertEqual(t.accept(t.batch(2, t.one, done=0))["status"], "conflict")
        conflict = self.snapshot()
        self.assertEqual(len({x["checkpoint"] for x in (first, gap, current, conflict)}), 4)
        self.assertEqual(command("grant-checkpoint"), default)
        self.assertEqual(command("grant-checkpoint", "--include-outbox"), outbound)
        output = command("grant-checkpoint", "--include-streams", text=True)
        for value in ("Portal", "P-9", t.grant["recipient"]):
            self.assertNotIn(value, output)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            command("grant-checkpoint", "--include-streams", "--include-outbox")

    def test_deferred_without_retained_data(self):
        t = self.t
        t.accept(t.one)
        first = self.snapshot()
        folder = t.root / "incoming"
        folder.mkdir()
        (folder / "progress-3.json").write_bytes(t.seal(t.three))
        with patch.object(team_batches, "MAX_PENDING", 1):
            team_batches.receive(t.db, t.grant, t.receiver, folder=folder)
        latest = self.snapshot()
        self.assertEqual(latest["received_batches"], 1)
        self.assertNotEqual(first, latest)

    def test_history_and_projection_covered(self):
        t = self.t
        t.accept(t.one)
        t.accept(t.three)
        original = self.snapshot()
        for statement in (
            "UPDATE progress_batches SET body=NULL WHERE position=3",
            "UPDATE progress_events SET body=json_set(body, '$.done',0)",
            "DELETE FROM progress_heads",
            "DELETE FROM progress_counts",
            "UPDATE progress_streams SET dispute=2",
        ):
            with self.subTest(statement=statement):
                t.db.execute(statement)
                self.assertNotEqual(team_checkpoints.grant_checkpoint(t.db, include_streams=True), original)
                t.db.rollback()
                self.assertEqual(self.snapshot(), original)

    def test_combined_state(self):
        t = self.t
        t.accept(t.one)
        before = self.snapshot()
        with t.db:
            team_batches.publisher_tables(t.db)
            t.db.execute("INSERT INTO progress_grants VALUES (?,?,?)", ("a" * 64, 1, "b" * 64))
        granted = self.snapshot()
        self.assertNotEqual(before, granted)
        with t.db:
            t.db.execute("INSERT INTO progress_outbox VALUES (?,?,?,?)", ("a" * 64, 1, "c" * 64, b"sealed"))
        self.assertEqual((self.snapshot()["queued_batches"], self.snapshot()["received_batches"]), (1, 1))
        self.assertNotEqual(self.snapshot()["checkpoint"], granted["checkpoint"])

    def test_malformed_storage(self):
        t = self.t
        t.accept(t.one)
        for statement in (
            "DROP TABLE progress_heads",
            "DELETE FROM progress_streams",
            "UPDATE progress_batches SET position=0",
            "UPDATE progress_streams SET dispute=1",
            "UPDATE progress_counts SET totals=zeroblob(100)",
        ):
            with self.subTest(statement=statement):
                t.db.execute("BEGIN")
                t.db.execute(statement)
                with self.assertRaisesRegex(Error, "invalid received progress"):
                    team_checkpoints.grant_checkpoint(t.db, include_streams=True)
                t.db.rollback()
