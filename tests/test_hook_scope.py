"""Named consumer status remains conservative when filters skip a withdrawal."""

import io
import json
import os
import subprocess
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
