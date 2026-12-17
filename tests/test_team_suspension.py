"""Offline control of a local progress publisher, with synthetic credentials."""

import io
import json
import os
import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from unittest.mock import patch

from dailies import cli, sharing, team_suspension
from dailies.storage import Store
from dailies.tracker import Error
from tests import test_team_outbox


class Suspension(unittest.TestCase):
    def setUp(self):
        t = self.t = test_team_outbox.Outbox()
        self.addCleanup(t.doCleanups)
        t.setUp()
        self.disabled = t.root / "disabled.yaml"
        self.propose()

    def propose(self, **changes):
        self.disabled.write_text(json.dumps({**self.t.local, "epoch": 2, "enabled": False, **changes}))

    def run_command(self, confirm=None, *, text=False, unused=False):
        args = ["team-suspend", "--previous", str(self.t.grant), "--grant", str(self.disabled)]
        if unused:
            args.append("--before-first-send")
        if confirm:
            args.extend(["--confirm", confirm])
        if not text:
            args.append("--json")
        with redirect_stdout(io.StringIO()) as output:
            cli.main(args)
        return output.getvalue() if text else json.loads(output.getvalue())

    def stored(self):
        return self.t.conn.execute("SELECT epoch FROM progress_grants").fetchone()[0]

    def test_unavailable_folder(self):
        t = self.t
        t.send()
        events = t.conn.execute("SELECT * FROM events").fetchall()
        queue = t.conn.execute("SELECT * FROM progress_outbox").fetchall()
        offline = t.root / "unmounted"
        t.folder.rename(offline)
        preview = self.run_command()
        self.assertEqual(
            (preview["retained"], preview["status"], preview["changed"]), (1, "preview", False)
        )
        token = preview["confirmation"]
        self.assertIn("--confirm " + token, self.run_command(text=True))
        self.assertEqual(self.stored(), 1)
        result = self.run_command(token)
        self.assertEqual(
            (result["status"], result["changed"], result["confirmation"]), ("suspended", True, None)
        )
        self.assertNotIn("--confirm", self.run_command(text=True))
        self.assertFalse(self.run_command(token)["changed"])
        self.assertEqual(self.stored(), 2)
        self.assertFalse(t.folder.exists())
        offline.rename(t.folder)
        for selection in [[], ["--replay", "1"]]:
            with self.assertRaisesRegex(Error, "Stale"):
                t.send(*selection)
        self.assertEqual(t.conn.execute("SELECT * FROM events").fetchall(), events)
        self.assertEqual(t.conn.execute("SELECT * FROM progress_outbox").fetchall(), queue)
        t.authorize(epoch=3)
        self.assertEqual(t.send()["position"], 1)
        t.authorize()
        with self.assertRaisesRegex(Error, "No matching"):
            self.run_command(token)
        self.assertEqual(self.stored(), 3)

    def test_previous_epoch_is_unknown_after_suspension(self):
        self.t.send()
        self.propose(epoch=3)
        applied = self.run_command(self.run_command()["confirmation"])
        self.assertEqual(applied["previous_epoch"], 1)
        self.t.authorize(epoch=2)
        self.assertIsNone(self.run_command()["previous_epoch"])
        self.assertIn("Epoch 3 ·", self.run_command(text=True))
        self.assertNotIn("2 → 3", self.run_command(text=True))

    def test_invalid_and_unknown(self):
        with self.assertRaisesRegex(Error, "No matching"):
            self.run_command()
        self.t.send()
        for attrs in (
            dict(enabled=True),
            dict(epoch=1),
            dict(project="Other"),
            dict(exchange="other"),
            dict(public_key="a" * 64),
            dict(recipient="b" * 64),
        ):
            self.propose(**attrs)
            with self.assertRaises(Error):
                self.run_command()
        self.disabled.write_text("name: [SAMPLE")
        with self.assertRaisesRegex(Error, "UTF-8") as bad:
            self.run_command()
        self.assertNotIn("SAMPLE", str(bad.exception))
        self.assertEqual(self.stored(), 1)

    def test_changed_state_and_interruption(self):
        self.t.send()
        token = self.run_command()["confirmation"]
        self.t.send()
        with self.assertRaisesRegex(Error, "changed"):
            self.run_command(token)
        token = self.run_command()["confirmation"]
        self.propose(epoch=3)
        with self.assertRaisesRegex(Error, "changed"):
            self.run_command(token)
        self.propose()
        original = team_suspension._load

        def replace(path):
            result = original(path)
            if path == self.disabled:
                self.propose(epoch=4)
            return result

        with patch.object(team_suspension, "_load", replace), self.assertRaisesRegex(Error, "changed"):
            self.run_command(token)
        self.propose()
        self.t.conn.execute("""CREATE TRIGGER interrupt AFTER UPDATE ON progress_grants
            BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "interrupted"):
            self.run_command(token)
        self.assertEqual(self.stored(), 1)
        self.t.conn.execute("DROP TRIGGER interrupt")
        self.assertEqual(self.run_command(token)["retained"], 2)

    def test_suspended_grant_rejects_older_restore(self):
        from dailies import recovery, team_batches

        def command(*args):
            with redirect_stdout(io.StringIO()) as output:
                cli.main([*args, "--json"])
            return json.loads(output.getvalue())

        t = self.t
        old, current, target = (t.root / name for name in ("old.db", "current.db", "restore.db"))
        empty = command("grant-checkpoint")
        self.assertEqual(set(empty), {"checkpoint", "publishers", "receivers"})
        self.assertEqual((empty["publishers"], empty["receivers"]), (0, 0))
        with t.conn:
            team_batches.publisher_tables(t.conn)
        self.assertEqual(command("grant-checkpoint"), empty)
        t.send()
        before = command("grant-checkpoint")
        self.assertEqual(before["publishers"], 1)
        command("backup", str(old))
        self.run_command(self.run_command()["confirmation"])
        after = command("grant-checkpoint")
        self.assertNotEqual(before["checkpoint"], after["checkpoint"])
        command("backup", str(current))
        with self.assertRaisesRegex(Error, "only to restores"):
            recovery.snapshot(current, target, grant_checkpoint=after["checkpoint"])
        with patch.dict(os.environ, DAILIES_DB=str(target)):
            with self.assertRaisesRegex(Error, "Stream grant checkpoint mismatch"):
                command("restore", str(old), "--grant-checkpoint", after["checkpoint"])
            self.assertFalse(target.exists())
            command("restore", str(current), "--grant-checkpoint", after["checkpoint"])
            self.assertEqual(command("grant-checkpoint"), after)
            with closing(sqlite3.connect(target)) as db:
                self.assertEqual(sharing.state(db)[0], 1)

    def test_restore_requires_new_preview(self):
        t = self.t
        t.send()
        token = self.run_command()["confirmation"]
        backup = t.root / "backup.db"
        restored = t.root / "restored.db"
        with redirect_stdout(io.StringIO()):
            cli.main(["backup", str(backup)])
        with patch.dict(os.environ, DAILIES_DB=str(restored)):
            with redirect_stdout(io.StringIO()):
                cli.main(["restore", str(backup)])
            with self.assertRaisesRegex(Error, "changed"):
                self.run_command(token)
            result = self.run_command(self.run_command()["confirmation"])
            self.assertEqual((result["retained"], result["status"]), (1, "suspended"))
            with closing(sqlite3.connect(restored)) as db:
                self.assertEqual(sharing.state(db)[0], 1)
                self.assertEqual(db.execute("SELECT epoch FROM progress_grants").fetchone(), (2,))
        self.assertEqual(self.stored(), 1)

    def test_other_stream_and_global_pause(self):
        t = self.t
        t.send()
        other = "aaaaaaaa-2222-3333-4444-555555555555"
        t.authorize(stream=other)
        t.send()
        t.authorize()
        with closing((store := Store(t.db)).db), store.db:
            sharing.pause(store, "incident", "Morgan")
        result = self.run_command(self.run_command()["confirmation"])
        self.assertTrue(result["changed"])
        self.assertEqual(
            t.conn.execute("SELECT epoch FROM progress_grants ORDER BY epoch").fetchall(), [(1,), (2,)]
        )
        self.assertEqual(sharing.state(t.conn)[0], 1)
        t.authorize(stream=other)
        with self.assertRaisesRegex(Error, "paused"):
            t.send()

    def test_before_first_send(self):
        t = self.t
        original = t.db.read_bytes()
        self.assertIn("No registered stream", self.run_command(text=True, unused=True))
        preview = self.run_command(unused=True)
        self.assertEqual(t.db.read_bytes(), original)
        self.assertEqual(preview["status"], "preview")
        self.assertTrue(preview["before_first_send"])
        self.assertIsNone(preview["previous_epoch"])
        self.assertEqual(preview["retained"], 0)
        token = preview["confirmation"]
        with self.assertRaisesRegex(Error, "changed"):
            self.run_command("wrong", unused=True)
        self.assertTrue(self.run_command(token, unused=True)["changed"])
        self.assertFalse(self.run_command(token, unused=True)["changed"])
        self.assertEqual(self.run_command()["status"], "suspended")
        with self.assertRaisesRegex(Error, "Stale"):
            t.send()
        self.assertFalse(list(t.folder.iterdir()))
        self.assertEqual(self.stored(), 2)
        t.authorize(epoch=3)
        self.assertEqual(t.send()["position"], 1)

    def test_unused_plan(self):
        t = self.t
        t.authorize(plan_issue="P-1")
        self.propose(plan_issue="P-1")
        with redirect_stdout(io.StringIO()) as output:
            cli.main(["team-plan", "preview", "--grant", str(t.grant), "--json"])
        selection = json.loads(output.getvalue())["confirm"]
        self.run_command(self.run_command(unused=True)["confirmation"], unused=True)
        with self.assertRaisesRegex(Error, "Stale"):
            t.send("--plan", selection)
        self.assertFalse(list(t.folder.iterdir()))

    def test_registration_during_review(self):
        from dailies import team, team_batches

        t = self.t
        token = self.run_command(unused=True)["confirmation"]
        scope = team_batches.contract(t.local)
        with t.conn:
            team_batches.publisher_tables(t.conn)
            t.conn.execute("INSERT INTO progress_grants VALUES (?,?,?)", (scope, 1, team.digest(t.local)))
        for unused in (False, True):
            with self.assertRaisesRegex(Error, "changed"):
                self.run_command(token, unused=unused)
        self.assertEqual(self.stored(), 1)
        self.assertEqual(t.send()["position"], 1)
        with t.conn:
            t.conn.execute("DELETE FROM progress_grants")
        with self.assertRaisesRegex(Error, "changed"):
            self.run_command(token, unused=True)
        t.conn.execute("DROP TABLE progress_grants")
        with self.assertRaisesRegex(Error, "No matching"):
            self.run_command(token, unused=True)

    def test_prepared_suspension_rollback_and_checkpoint(self):
        from dailies import team_batches

        t = self.t

        def checkpoint():
            with redirect_stdout(io.StringIO()) as output:
                cli.main(["grant-checkpoint", "--json"])
            return json.loads(output.getvalue())

        with closing((store := Store(t.db)).db), store.db:
            sharing.pause(store, "incident", "Morgan")
        before = checkpoint()
        token = self.run_command(unused=True)["confirmation"]
        with t.conn:
            team_batches.publisher_tables(t.conn)
            t.conn.execute("""CREATE TRIGGER interrupt AFTER INSERT ON progress_grants
                BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "interrupted"):
            self.run_command(token, unused=True)
        self.assertEqual(checkpoint(), before)
        t.conn.execute("DROP TRIGGER interrupt")
        self.assertTrue(self.run_command(token, unused=True)["changed"])
        self.assertEqual(checkpoint()["publishers"], 1)
        with self.assertRaisesRegex(Error, "paused"):
            t.send()

    def test_other_stream_keeps_its_queue_before_first_send(self):
        t = self.t
        t.authorize(stream="aaaaaaaa-2222-3333-4444-555555555555")
        t.send()
        queue = t.conn.execute("SELECT * FROM progress_outbox").fetchall()
        t.authorize()
        token = self.run_command(unused=True)["confirmation"]
        self.run_command(token, unused=True)
        self.assertEqual(t.conn.execute("SELECT * FROM progress_outbox").fetchall(), queue)
        self.assertEqual(
            t.conn.execute("SELECT epoch FROM progress_grants ORDER BY epoch").fetchall(), [(1,), (2,)]
        )
