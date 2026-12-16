"""Disposable issue plans, explicit consent and protected receipt."""

import io
import json
import os
import unittest
from contextlib import closing, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from dailies import cli, handoff, policy, team, team_batches, team_plans
from dailies.storage import Store
from dailies.tracker import Error
from tests import test_team_grants


class Plans(unittest.TestCase):
    def setUp(self):
        g = self.g = test_team_grants.Grants()
        self.addCleanup(g.doCleanups)
        g.setUp()
        self.t = g.t
        self.prepared = g.prepare(plan_issue="P-1")
        self.local = policy.load_yaml(self.t.grant.read_text())
        self.store = Store(self.t.db)
        self.addCleanup(self.store.db.close)
        self.write("add", name="Confirm invoice", parent=1, test=True)
        self.write("depends", add="dailies:invoice", condition="Private requirement", tasks=[2])

    def write(self, kind, **data):
        self.store.write("P-1", kind, "Sam", **data)

    def run_plan(self, operation="preview", *, text=False, extra=()):
        with redirect_stdout(io.StringIO()) as output:
            cli.main(
                [
                    "team-plan",
                    operation,
                    "--grant",
                    str(self.t.grant),
                    *extra,
                    *([] if text else ["--json"]),
                ]
            )
        raw = output.getvalue()
        for private in ("Private requirement", "Sam", "hidden note", str(self.t.root)):
            self.assertNotIn(private, raw)
        return raw if text else json.loads(raw)

    def publish(self):
        result = self.run_plan()
        return Path(self.t.send("--plan", result["confirm"])["file"])

    def test_review_and_consent(self):
        self.assertEqual(self.prepared["plan_issue"], "P-1")
        self.assertIn("Under #1", self.run_plan(text=True))
        preview = self.run_plan()
        self.assertEqual(preview["plan"]["requirements"], [{"ref": "dailies:invoice", "tasks": [2]}])
        self.assertEqual(preview["plan"]["tasks"][0]["status"], "group")
        self.write("note", detail="hidden note")
        with self.assertRaisesRegex(Error, "Plan or grant changed"):
            self.t.send("--plan", preview["confirm"])
        self.assertEqual(self.t.inspect()["queued"], 0)
        with self.assertRaisesRegex(Error, "dedicated"):
            self.t.send()
        self.t.authorize()
        with self.assertRaisesRegex(Error, "dedicated"):
            self.run_plan()
        with self.assertRaisesRegex(Error, "dedicated"):
            self.t.send("--plan", preview["confirm"])
        with self.assertRaisesRegex(Error, "recipient-key"):
            self.run_plan("show")
        with self.assertRaisesRegex(Error, "recipient-key"):
            self.run_plan(extra=["--recipient-key", "x"])
        self.assertEqual(list(self.t.folder.iterdir()), [])

    def test_drop_last_child_preserves_pin_and_rejects_obsolete_binding(self):
        self.write("add", name="Check receipt")
        self.write("drop", id=2)
        with self.assertRaisesRegex(Error, "Invalid shared"):
            self.run_plan()
        self.write("depends", set_tasks="dailies:invoice", tasks=[3])
        result = self.run_plan()
        self.assertEqual([t["id"] for t in result["plan"]["tasks"]], [3])
        self.assertEqual(result["plan"]["pin"], handoff.preview(self.store, "P-1")["pin"])
        self.assertEqual(result["plan"]["requirements"][0]["tasks"], [3])

    def test_drop_nested_group(self):
        self.write("add", name="Nested", parent=1)
        self.write("add", name="Child", parent=3)
        self.write("drop", id=4)
        self.assertEqual([task["id"] for task in self.run_plan()["plan"]["tasks"]], [1, 2])

    def test_grant_separation_and_conflict(self):
        t = self.t
        raw = self.publish().read_bytes()
        recipient = t.receiver.receiver
        db = t.receiver.db
        doc = team_batches.open_batch(raw, self.local, recipient)
        counts = dict(self.local)
        del counts["plan_issue"]
        with self.assertRaisesRegex(Error, "Invalid batch"):
            team_batches.validate(dict(doc, grant=team.digest(counts)), counts)
        with self.assertRaisesRegex(Error, "single issue"):
            team_batches.validate(dict(doc, events=doc["events"] * 2), self.local)
        team_batches.receive(db, self.local, recipient, raw)
        other = dict(doc, plan=dict(doc["plan"], title="Conflicting copy"))
        result = team_batches.receive(db, self.local, recipient, t.receiver.seal(other))
        self.assertEqual(result["status"], "conflict")
        self.assertEqual(
            team_plans.snapshot(db, self.local, recipient[2]),
            dict(schema=team_plans.SCHEMA, status="conflict"),
        )

    def test_reject_invalid_plan(self):
        result = self.run_plan()
        event, plan = result["event"], result["plan"]
        for invalid in [
            dict(plan, extra="x"),
            dict(plan, tasks=[]),
            dict(plan, tasks=[dict(plan["tasks"][0], parent=1)]),
            dict(plan, requirements=[dict(ref="a", tasks=[3])]),
        ]:
            with self.assertRaisesRegex(Error, "Invalid shared"):
                team_plans.validate(invalid, event, self.local)
        with self.assertRaisesRegex(Error, "Blocked"):
            team_plans.validate(dict(plan, title="password=example"), event, self.local)
        with self.assertRaisesRegex(Error, "128 KiB"):
            team_plans.validate(
                dict(
                    plan,
                    tasks=[dict(plan["tasks"][1], id=i + 1, parent=0, name="x" * 1024) for i in range(140)],
                ),
                dict(event, total=140),
                self.local,
            )

    @unittest.skipUnless(find_spec("sqlcipher3"), "Requires SQLCipher")
    def test_protected_receipt_and_withdrawal(self):
        self.g.receiver()
        self.g.copy.write_bytes(self.t.grant.read_bytes())
        self.assertIn("Plan details enabled", self.g.check(self.prepared["digest"], text=True))
        first = self.publish()
        self.write("add", name="Verify totals")
        latest = self.run_plan()
        second = self.publish()
        keys = ["--recipient-key", str(self.g.reader)]

        def receive(file=None):
            with redirect_stdout(io.StringIO()) as out:
                cli.main(
                    [
                        "team-receive",
                        "--grant",
                        str(self.t.grant),
                        *keys,
                        "--json",
                        *(["--file", str(file)] if file else []),
                    ]
                )
            self.assertNotIn("Verify totals", out.getvalue())
            return json.loads(out.getvalue())

        def show(text=False):
            return self.run_plan("show", extra=keys, text=text)

        with patch.dict(os.environ, DAILIES_DB=str(self.g.w)):
            receive()
            self.assertEqual(show()["status"], "empty")
            receive(second)
            self.assertEqual(show()["status"], "gap")
            self.assertIn("withheld", show(True))
            self.assertEqual(receive(first)["cursor"], 2)
            self.assertEqual(show()["plan"], latest["plan"])
            self.assertIn("Read only", show(True))
            self.assertEqual(receive(first)["cursor"], 2)
            self.assertEqual(show()["position"], 2)
            with closing(Store(self.g.w).db) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT count(body) FROM progress_batches").fetchone()[0], 1)
            self.t.grant.write_text(json.dumps(dict(self.local, enabled=False, epoch=2)))
            self.assertEqual(receive()["status"], "suspended")
            self.assertEqual(show()["status"], "suspended")
            self.t.grant.write_bytes(self.g.copy.read_bytes())
            with self.assertRaisesRegex(Error, "different|current|Reconcile|Run"):
                show()
