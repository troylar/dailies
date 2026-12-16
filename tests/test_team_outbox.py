"""Publisher-side checks use disposable workspaces and encrypted batches."""

import io
import json
import os
import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, rollouts, sharing, team, team_batches, team_outbox
from dailies.storage import Store
from dailies.tracker import Error
from tests import test_team_batches


class Outbox(unittest.TestCase):
    def setUp(self):
        setup = test_team_batches.Batches()
        self.addCleanup(setup.doCleanups)
        setup.setUp()
        self.receiver = setup
        self.root = setup.root
        self.db = self.root / "publisher.db"
        self.folder = self.root / "folder"
        self.folder.mkdir()
        self.grant = self.root / "grant.yaml"
        with closing((store := Store(self.db)).db):
            self.local = dict(
                setup.grant,
                source=store.db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0],
            )
            store.write("P-1", "plan", "Sam", project="Portal", title="Private description")
            store.write("P-1", "add", "Sam", name="Private task")
        self.authorize()
        self.enterContext(patch.dict(os.environ, DAILIES_DB=str(self.db)))
        self.args = ["--grant", str(self.grant), "--folder", str(self.folder)]
        self.conn = self.enterContext(closing(sqlite3.connect(self.db)))

    def authorize(self, **changes):
        self.grant.write_text(json.dumps(dict(self.local, **changes)))

    def send(self, *selection):
        with redirect_stdout(io.StringIO()) as output:
            cli.main(
                [
                    "team-send",
                    *self.args,
                    "--signing-key",
                    str(self.root / "publisher.key"),
                    "--recipients",
                    str(self.root / "recipients.yaml"),
                    "--json",
                    *(selection or ["--issue", "P-1"]),
                ]
            )
        return json.loads(output.getvalue())

    def inspect(self, *args, text=False):
        with redirect_stdout(io.StringIO()) as output:
            cli.main(["team-outbox", *self.args, *args, *([] if text else ["--json"])])
        raw = output.getvalue()
        for private in ("P-1", "Private", self.local["recipient"], str(self.root), "Sam"):
            self.assertNotIn(private, raw)
        return raw if text else json.loads(raw)

    def test_replay_missing_and_review(self):
        before = self.conn.execute("SELECT * FROM events").fetchall()
        self.assertEqual(
            self.inspect(),
            dict(
                schema="dailies.team-outbox.v1",
                status="checked",
                epoch=1,
                queued=0,
                items=[],
                next_start=None,
                delivery="unknown",
            ),
        )
        self.assertFalse(
            self.conn.execute("SELECT 1 FROM sqlite_master WHERE name='progress_grants'").fetchone()
        )
        with (
            patch.object(rollouts, "private_file", side_effect=OSError),
            self.assertRaisesRegex(Error, "--replay 1"),
        ):
            self.send()
        self.assertIn("Missing locally · Check sync before --replay 1", self.inspect(text=True))
        self.assertEqual(list(self.folder.iterdir()), [])
        first = Path(self.send("--replay", "1")["file"])
        second = Path(self.send()["file"])
        third = Path(self.send()["file"])
        fourth = Path(self.send()["file"])
        second.unlink()
        third.write_bytes(b"unexpected")
        fourth.unlink()
        fourth.mkdir()
        queue = self.conn.execute("SELECT * FROM progress_outbox").fetchall()
        with patch.object(rollouts, "private_file", side_effect=AssertionError):
            result = self.inspect()
        self.assertEqual(
            result["items"],
            [
                dict(position=i, status=value)
                for i, value in enumerate(["present", "missing", "review", "review"], 1)
            ],
        )
        self.assertIn("Delivery unknown", self.inspect(text=True))
        self.assertEqual(self.conn.execute("SELECT * FROM events").fetchall(), before)
        self.assertEqual(self.conn.execute("SELECT * FROM progress_outbox").fetchall(), queue)
        self.assertEqual(first.read_bytes(), queue[0][3])
        self.assertEqual(third.read_bytes(), b"unexpected")
        self.assertFalse(second.exists())

    def test_mirror_replay_and_per_folder_inspection(self):
        mirror = self.root / "mirror"
        mirror.mkdir()
        self.args.extend(["--folder", str(mirror)])
        write = rollouts.private_file

        def interrupt(path, writer):
            if path.parent == mirror:
                raise OSError
            write(path, writer)

        with (
            patch.object(rollouts, "private_file", side_effect=interrupt),
            self.assertRaisesRegex(Error, "folder 2 of 2.*--replay 1"),
        ):
            self.send()
        self.assertEqual(
            self.inspect()["items"], [dict(position=1, status="missing", copies=["present", "missing"])]
        )
        self.assertIn("Folder 2 · Missing", self.inspect(text=True))
        self.assertEqual(
            self.send("--replay", "1"),
            dict(position=1, status="written locally", copies=2, delivery="unknown"),
        )
        first = next(self.folder.iterdir())
        second = mirror / first.name
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertEqual(self.inspect()["queued"], 1)
        self.assertEqual(self.send()["position"], 2)
        result = team_batches.receive(
            self.receiver.db, self.local, self.receiver.receiver, folder=(self.folder, mirror)
        )
        self.assertEqual((result["verified"], result["advanced"]), (4, 2))
        second.write_bytes(b"changed")
        with self.assertRaisesRegex(Error, "folder 2 of 2"):
            self.send("--replay", "1")
        self.assertEqual(
            self.inspect()["items"][0], dict(position=1, status="review", copies=["present", "review"])
        )
        self.assertEqual(second.read_bytes(), b"changed")
        self.args = self.args[:-2]
        first.write_bytes(b"other")
        with self.assertRaisesRegex(Error, "differs"):
            self.send("--replay", "1")

    def test_validate_all_before_queueing_and_recheck_each_destination(self):
        mirror = self.root / "mirror"
        self.args.extend(["--folder", str(mirror)])
        with self.assertRaisesRegex(Error, "existing batch"):
            self.send()
        mirror.mkdir()
        with self.assertRaisesRegex(Error, "outside"):
            self.send("--issue", "P-1", "--folder", str(self.root))
        self.assertEqual(self.inspect()["queued"], 0)
        write = rollouts.private_file

        def replace(path, writer):
            write(path, writer)
            mirror.rename(self.root / "previous")
            mirror.mkdir()

        with (
            patch.object(rollouts, "private_file", side_effect=replace),
            self.assertRaisesRegex(Error, "folder 2 of 2"),
        ):
            self.send()
        self.assertEqual(list(mirror.iterdir()), [])
        self.assertEqual(self.send("--replay", "1")["position"], 1)

        def suspend(path, writer):
            write(path, writer)
            self.authorize(enabled=False, epoch=2)

        with (
            patch.object(rollouts, "private_file", side_effect=suspend),
            self.assertRaisesRegex(Error, "folder 2 of 2"),
        ):
            self.send()
        self.assertEqual(len(list(mirror.iterdir())), 1)
        self.assertEqual(self.inspect()["status"], "suspended")
        self.assertEqual(self.send()["status"], "suspended")

    def test_writer_contention_after_first_copy_reports_replay_position(self):
        mirror = self.root / "mirror"
        mirror.mkdir()
        self.args.extend(["--folder", str(mirror)])

        def contend(sql):
            if sql == "BEGIN IMMEDIATE" and any(self.folder.iterdir()):
                self.conn.execute("BEGIN IMMEDIATE")

        def monitored(*args, **kwargs):
            store = Store(*args, **kwargs)
            store.db.set_trace_callback(contend)
            return store

        try:
            with (
                patch.object(team_batches, "Store", monitored),
                self.assertRaisesRegex(Error, "folder 2 of 2.*--replay 1"),
            ):
                self.send()
        finally:
            self.conn.rollback()
        self.assertEqual(self.inspect()["items"][0]["copies"], ["present", "missing"])
        self.assertEqual(self.send("--replay", "1")["copies"], 2)
        self.assertEqual(self.inspect()["queued"], 1)

    def test_limits(self):
        self.send()
        scope = self.conn.execute("SELECT scope FROM progress_grants").fetchone()[0]
        with self.conn:
            self.conn.executemany(
                "INSERT INTO progress_outbox VALUES(?,?,?,?)",
                ((scope, i, str(i), str(i).encode()) for i in range(2, 4097)),
            )
        with patch.object(team, "read_regular", wraps=team.read_regular) as read:
            page = self.inspect()
            self.assertEqual(read.call_count, 52)
        self.assertEqual((page["queued"], page["next_start"], len(page["items"])), (4096, 51, 50))
        self.assertIn("Continue with --start 51", self.inspect(text=True))
        mirror = self.root / "mirror"
        mirror.mkdir()
        with patch.object(team, "read_regular", wraps=team.read_regular) as read:
            page = self.inspect("--folder", str(mirror))
            self.assertEqual(read.call_count, 52)
        self.assertEqual((page["queued"], page["next_start"], len(page["items"])), (4096, 26, 25))
        self.assertEqual(self.inspect("--start", "4096")["items"], [dict(position=4096, status="missing")])
        with self.assertRaisesRegex(Error, "4096"):
            self.inspect("--start", "4097")
        with self.conn:
            self.conn.execute("DELETE FROM progress_outbox WHERE position=4")
        with self.assertRaisesRegex(Error, "Incomplete"):
            self.inspect()

    def test_scope_and_suspension(self):
        self.send()
        self.authorize(stream="aaaaaaaa-2222-3333-4444-555555555555")
        self.assertEqual(self.inspect()["queued"], 0)
        self.authorize(epoch=2)
        with self.assertRaisesRegex(Error, "changed"):
            self.inspect()
        self.authorize(source="aaaaaaaa-2222-3333-4444-555555555555")
        with self.assertRaisesRegex(Error, "different publisher"):
            self.inspect()
        self.authorize(enabled=False)
        self.assertIn("withheld", self.inspect(text=True))
        self.authorize(expires=1)
        self.assertEqual(self.inspect(), dict(status="suspended", schema=team_outbox.SCHEMA))
        self.authorize()
        self.assertEqual(self.inspect()["queued"], 1)
        with self.assertRaisesRegex(Error, "No queued"):
            self.inspect("--start", "2")

    def test_private_grant_errors(self):
        self.grant.unlink()
        with self.assertRaisesRegex(Error, "Cannot read") as missing:
            self.inspect()
        self.assertNotIn(str(self.root), str(missing.exception))
        self.grant.write_text("title: [PRIVATE-OPERATOR")
        with self.assertRaisesRegex(Error, "valid UTF-8 YAML") as malformed:
            self.inspect()
        self.assertNotIn("PRIVATE-OPERATOR", str(malformed.exception))
        self.authorize()
        self.send()

        def removed(folder, payload):
            self.grant.unlink()
            return "present"

        with (
            patch.object(team_outbox, "_compare", removed),
            self.assertRaisesRegex(Error, "Cannot read") as changed,
        ):
            self.inspect()
        self.assertNotIn(str(self.root), str(changed.exception))

    def test_concurrent_append(self):
        self.send()
        original = team_outbox._compare

        def append(folder, payload):
            self.send()
            return original(folder, payload)

        with patch.object(team_outbox, "_compare", append), self.assertRaisesRegex(Error, "changed"):
            self.inspect()
        self.assertEqual(self.inspect()["queued"], 2)
        self.grant.write_bytes(b"\xff")
        with self.assertRaisesRegex(Error, "UTF-8"):
            self.inspect()

    def test_folder_and_concurrent_change(self):
        self.send()
        original = team_outbox._compare

        def change(folder, payload):
            value = original(folder, payload)
            self.authorize(epoch=2)
            return value

        with patch.object(team_outbox, "_compare", change), self.assertRaisesRegex(Error, "changed"):
            self.inspect()
        self.authorize()

        def replaced(folder, payload):
            folder.rename(self.root / "old")
            folder.mkdir()
            return original(folder, payload)

        with patch.object(team_outbox, "_compare", replaced), self.assertRaisesRegex(Error, "unavailable"):
            self.inspect()
        self.folder.rmdir()
        with self.assertRaisesRegex(Error, "unavailable"):
            self.inspect()
        self.folder.mkdir()

        def pause(folder, payload):
            with closing((writer := Store(self.db)).db), writer.db:
                sharing.pause(writer, "incident", "Pat")
            return original(folder, payload)

        with patch.object(team_outbox, "_compare", pause), self.assertRaisesRegex(Error, "paused"):
            self.inspect()
