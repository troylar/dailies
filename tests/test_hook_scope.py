"""Named consumer status remains conservative when filters skip a withdrawal."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from dailies import changelog, cli, hook_scope, hooks, web, withdrawals
from dailies.storage import Store
from dailies.tracker import Error


class Scope(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "work.db"
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=str(root),
                DAILIES_DB=str(self.path),
                DAILIES_FEATURE="",
                DAILIES_SESSION="",
                DAILIES_USER="demo",
            )
        )
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.store.write("A", "plan", "dev", title="Demo", project="Work")
        self.uid = self.store.write("A", "note", "dev", detail="fixture body")[0]["note"]
        self.run = Mock(return_value=subprocess.CompletedProcess([], 0))

    def send(self, name, **opts):
        hooks.dispatch(self.store, ["receiver"], name=name, run=self.run, **opts)

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            cli.main(["withdraw", "A", *args])
        return output.getvalue()

    def test_scoped_changes(self):
        self.store.write("B", "plan", "Sam", project="Other", title="Other title")
        with redirect_stdout(io.StringIO()) as out:
            cli.main(["events", "--metadata-only", "--project", "Work"])
        events = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([e["kind"] for e in events], ["plan", "note"])
        for change, full in zip(events, self.store.event_batch(0, 2), strict=True):
            expected = {k: full[k] for k in ("project", "feature", "kind", "at", "id", "seq")}
            self.assertEqual(change, dict(expected, schema="dailies.change.v1"))
        opts = dict(project="Work", metadata_only=True)
        self.send("alerts", **opts)
        self.assertEqual(self.run.call_args.kwargs["input"], out.getvalue().encode())
        self.send("alerts", **opts)
        self.run.assert_called_once()
        with redirect_stdout(io.StringIO()) as receipt:
            cli.main(["receipt", "alerts", "--json"])
        self.assertEqual(
            json.loads(receipt.getvalue()),
            dict(
                name="alerts",
                project="Work",
                feature=None,
                kinds=[],
                scanned_through=3,
                schema="dailies.hook-receipt.v2",
                event_schema="dailies.change.v1",
            ),
        )
        with redirect_stdout(io.StringIO()) as receipt:
            cli.main(["receipt", "alerts"])
        self.assertIn("Metadata only", receipt.getvalue())
        self.command("--note", self.uid)
        self.send("alerts", **opts)
        self.assertEqual(json.loads(self.run.call_args.kwargs["input"])["kind"], "record")
        self.assertEqual(json.loads(self.command("--status", self.uid, "--json"))["recipients"], [])
        with self.assertRaisesRegex(Error, "filters changed"):
            self.send("alerts", project="Work")
        with self.assertRaisesRegex(Error, "filters changed"):
            self.send("alerts", kind=["note"], **opts)
        self.send("journal", project="Work")
        with self.assertRaisesRegex(Error, "filters changed"):
            self.send("journal", **opts)

    def test_named_change_reader_and_bad_selector(self):
        target = self.path.parent / "received.json"
        reader = "import sys,pathlib; pathlib.Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())"
        cli.main(
            [
                "hook",
                "listener",
                "--project",
                "Work",
                "--metadata-only",
                "--kind",
                "note",
                "--",
                sys.executable,
                "-c",
                reader,
                str(target),
            ]
        )
        event = json.loads(target.read_bytes())
        self.assertEqual(event["schema"], "dailies.change.v1")
        self.assertNotIn("data", event)
        with self.store.db as db:
            db.execute(
                "UPDATE hook_cursors SET selection=?",
                (json.dumps(["Work", None, {"schema": "future", "kinds": []}]),),
            )
        with self.assertRaisesRegex(Error, "Unsupported hook selection"):
            cli.main(["receipt", "listener", "--json"])

    def test_change_retry_stops_on_withdrawal(self):
        self.run.return_value = subprocess.CompletedProcess([], 1)
        with self.assertRaisesRegex(Error, "Source page changed"):
            self.send(
                "alerts",
                project="Work",
                metadata_only=True,
                attempts=2,
                sleep=lambda _: self.command("--note", self.uid),
            )
        self.run.assert_called_once()
        self.assertEqual(self.store.db.execute("SELECT seq FROM hook_cursors").fetchone()[0], 0)

    def test_change_scope_required_before_checkpoint(self):
        with self.assertRaisesRegex(Error, "project"):
            self.send("alerts", metadata_only=True)
        self.run.assert_not_called()
        self.assertIsNone(self.store.db.execute("SELECT name FROM hook_cursors").fetchone())

    def test_change_retry_and_pause(self):
        from dailies import sharing

        first = subprocess.CompletedProcess([], 1)
        self.run.side_effect = [first, first]

        def stop(seconds):
            if seconds == 2:
                with self.store.db:
                    sharing.pause(self.store, "Review", "Sam")

        with self.assertRaisesRegex(Error, "paused"):
            self.send("alerts", project="Work", kind=["note"], metadata_only=True, attempts=3, sleep=stop)
        one, two = self.run.call_args_list
        self.assertEqual(one.kwargs["input"], two.kwargs["input"])
        self.assertEqual(json.loads(one.kwargs["input"])["kind"], "note")
        self.assertNotIn(b"fixture body", one.kwargs["input"])
        self.assertEqual(self.store.db.execute("SELECT seq FROM hook_cursors").fetchone()[0], 0)

    def test_plan_controls_hook_delivery_after_summary_damage(self):
        self.send("journal", project="Work")
        self.send("other", project="Other")
        self.command("--note", self.uid)
        with self.store.db as db:
            db.execute("UPDATE summaries SET project='Other' WHERE feature='A'")
        self.run.reset_mock()
        self.send("other", project="Other")
        self.run.assert_not_called()
        self.assertIn("journal", self.command("--status", self.uid))
        with db:
            db.execute("DELETE FROM summaries WHERE feature='A'")
        self.assertIn("pending", self.command("--status", self.uid))
        self.send("journal", project="Work")
        self.run.assert_called_once()
        self.assertIn(withdrawals.TOPIC.encode(), self.run.call_args.kwargs["input"])
        self.assertIn("hook accepted", self.command("--status", self.uid))

    def test_cursor_alone_is_not_acceptance(self):
        self.send("journal", project="Work")
        self.command("--note", self.uid)
        with self.store.db as db:
            db.execute("UPDATE hook_cursors SET seq=?", (self.store.latest_sequence(),))
            self.store.rebuild_summaries()
        result = json.loads(self.command("--status", self.uid, "--json"))
        self.assertEqual(result["recipients"][0]["status"], "unconfirmed")
        query = f"view=withdrawal&key=A&note={self.uid}"
        self.assertEqual(web.view(self.path, query, None, False)[2], result)

    def test_previous_exposure_outside_plan_still_requires_follow_up(self):
        self.send("legacy", project="Work")
        with self.store.db as db:
            db.execute("UPDATE hook_cursors SET selection=?", (json.dumps(["Other", "", []]),))
        self.command("--note", self.uid)
        self.assertIn("legacy  ·  note attempted  ·  filtered", self.command("--status", self.uid))

    def test_acceptance_and_checkpoint_rollback_together(self):
        self.send("journal")
        self.command("--note", self.uid)
        with (
            patch.object(hook_scope, "ensure_acceptances", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.send("journal")
        self.assertIn("pending", self.command("--status", self.uid))
        self.send("journal")
        self.assertIn("hook accepted", self.command("--status", self.uid))

    def test_status(self):
        with self.assertRaisesRegex(Error, "withdrawn"):
            self.command("--status", self.uid)
        self.send("other", project="Other")
        self.send("unrelated", feature="B")
        self.send("activity", kind=["add"])
        self.send("online", kind=["note", "record"])
        self.send("offline")
        self.send("filtered", kind=["note"])
        self.send("early", limit=1)
        self.run.side_effect = subprocess.TimeoutExpired("receiver", 1)
        with self.assertRaisesRegex(Error, "timed out"):
            self.send("timeout")
        self.run.side_effect = None
        self.command("--note", self.uid)
        self.send("online", kind=["note", "record"])
        self.send("filtered", kind=["note"])
        self.send("new")
        self.assertNotIn("fixture body", str(self.run.call_args))
        seq = self.store.latest_sequence()
        out = self.command("--status", self.uid, "--json")
        self.assertNotIn("fixture body", out)
        rows = json.loads(out)["recipients"]
        self.assertEqual(
            {r["hook"]: r["status"] for r in rows},
            dict(filtered="filtered", online="hook accepted", offline="pending", timeout="pending"),
        )
        self.assertTrue(all(r["attempted"] and not r["removal_verified"] for r in rows))
        self.assertEqual(seq, self.store.latest_sequence())
        self.send("timeout")
        self.assertIn("timeout  ·  note attempted  ·  hook accepted", self.command("--status", self.uid))
        with self.assertRaisesRegex(Error, "withdrawn"):
            hook_scope.report(self.store, "B", self.uid)

    def test_legacy_records_do_not_offer_unusable_delivery_links(self):
        feature = self.store.read("A")
        for payload in [None, [], {}, {"note": False}, {"note": "invalid"}]:
            event = dict(at=1000, kind="record", actor="demo", topic=withdrawals.TOPIC, payload=payload)
            entry = changelog.web_entry(feature, event, 2)
            self.assertNotIn("withdrawal", entry)
            self.assertNotEqual(entry["label"], "Note withdrawn")

    def test_web_status(self):
        self.send("Receiver")
        self.command("--note", self.uid)
        query = f"view=withdrawal&key=A&note={self.uid}"
        with self.assertRaisesRegex(Error, "unavailable"):
            web.view(self.path, query, None, True)
        with self.assertRaisesRegex(Error, "withdrawn"):
            web.view(self.path, query.replace("key=A", "key=B"), None, False)
        record = web.view(self.path, "key=A", None, False)[2]["issue"]["events"][0]
        self.assertEqual(record["withdrawal"], self.uid)
        self.assertEqual(record["label"], "Note withdrawn")
        expected = json.loads(self.command("--status", self.uid, "--json"))
        self.assertEqual(web.view(self.path, query, None, False)[2], expected)
        self.send("Receiver")
        self.assertEqual(
            web.view(self.path, query, None, False)[2]["recipients"][0]["status"], "hook accepted"
        )

    def test_old_and_stale(self):
        self.send("legacy")
        with self.store.db:
            self.store.db.execute("DROP TABLE hook_notes")
        stale = self.store.event_batch(0, 20)
        self.command("--note", self.uid)
        self.assertIn("earlier delivery possible", self.command("--status", self.uid))
        self.run.reset_mock()
        with (
            patch.object(self.store, "event_batch", return_value=stale),
            self.assertRaisesRegex(Error, "Note changed"),
        ):
            self.send("late")
        self.run.assert_not_called()
        self.assertEqual(
            self.store.db.execute("SELECT seq FROM hook_cursors WHERE name='late'").fetchone(), (0,)
        )
        self.assertNotIn("late", self.command("--status", self.uid))
