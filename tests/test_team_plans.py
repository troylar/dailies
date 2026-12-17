"""Disposable issue plans, explicit consent and protected receipt."""

import io
import json
import os
import unittest
from contextlib import ExitStack, closing, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from dailies import cli, handoff, policy, team, team_batches, team_compare, team_plans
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

    def test_pickup_scope(self):
        base = self.run_plan()
        group, child = base["plan"]["tasks"]

        def project(tasks, requirements=()):
            leaves = [t for t in tasks if t["status"] != "group"]
            event = dict(base["event"], total=len(leaves), done=sum(t["status"] == "done" for t in leaves))
            plan = dict(base["plan"], tasks=tasks, requirements=list(requirements))
            team_plans.validate(plan, event, self.local)
            result = team_plans.pickup(
                dict(status="received", position=2, epoch=1, event=event, plan=plan), None
            )
            with redirect_stdout(io.StringIO()) as text:
                team_plans.display(result, False)
            return result, text.getvalue()

        result, text = project([])
        self.assertIn("No tasks planned", text)
        self.assertFalse(result["pin_checked"])
        finished = dict(child, status="done", name="Finished leaf")
        result, text = project([group, finished])
        self.assertIn("0 left · 1/1 tasks done · Delivery unknown", text)
        self.assertEqual(result["groups"], [])
        self.assertNotIn("Finished leaf", str(result))
        active = dict(group, id=3, name="Live group", parent=0)
        nested = dict(group, id=4, name="Nested group", parent=3)
        leaves = [
            dict(child, id=i, status=s, parent=4, milestone="M1")
            for i, s in enumerate(("todo", "active", "failed", "suspended", "waiting"), 5)
        ]
        edges = [
            dict(ref="global", tasks=[]),
            dict(ref="scoped", tasks=[2, 5, 9]),
            dict(ref="old", tasks=[2]),
        ]
        result, text = project([group, finished, active, nested, *leaves], edges)
        self.assertEqual([t["id"] for t in result["items"]], [7, 9, 6, 8, 5])
        self.assertEqual(result["groups"], [active, nested])
        self.assertEqual(result["requirements"], [edges[0], dict(ref="scoped", tasks=[5, 9])])
        self.assertIn("Whole issue", text)
        self.assertIn("Test · Under #4 · M1", text)
        self.assertIn("Confirm pin with sender", text)
        self.assertEqual(result["remaining"], 5)
        self.assertNotIn("Finished leaf", text)
        self.assertEqual(
            team_plans.pickup(dict(status="conflict"), None),
            dict(schema=team_plans.PICKUP, status="conflict"),
        )
        with self.assertRaisesRegex(Error, "expect-pin"):
            self.run_plan("show", extra=["--expect-pin", base["plan"]["pin"]])
        with self.assertRaisesRegex(Error, "expect-pin"):
            self.run_plan("pickup", extra=["--expect-pin", "bad"])
        with self.assertRaisesRegex(Error, "recipient-key"):
            self.run_plan("pickup")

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

    def test_stream_checkpoint_covers_the_retained_plan(self):
        from dailies import team_checkpoints

        db = self.t.receiver.db
        raw = self.publish().read_bytes()
        team_batches.receive(db, self.local, self.t.receiver.receiver, raw)
        before = team_checkpoints.grant_checkpoint(db, include_streams=True)
        self.assertEqual(before["received_batches"], 1)
        db.execute("UPDATE progress_batches SET body=json_set(body,'$.plan.title','Revised plan')")
        self.assertNotEqual(team_checkpoints.grant_checkpoint(db, include_streams=True), before)
        db.rollback()
        self.assertEqual(team_checkpoints.grant_checkpoint(db, include_streams=True), before)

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

    def test_compare_accepted_only(self):
        t = self.t
        key = t.receiver.receiver
        db = t.receiver.db
        first = self.publish()
        raw = first.read_bytes()
        doc = team_batches.open_batch(raw, self.local, key)
        team_batches.receive(db, self.local, key, raw)
        with self.assertRaisesRegex(Error, "baseline"):
            self.run_plan("compare")
        with self.assertRaisesRegex(Error, "baseline"):
            self.run_plan("show", extra=["--baseline", str(first)])
        self.write("add", name="Confirm amount")
        second = self.publish()
        with self.assertRaisesRegex(Error, "already accepted"):
            team_plans.compare(db, self.local, key, second)
        wrong = first.parent / "wrong"
        wrong.write_bytes(t.receiver.seal(dict(doc, plan=dict(doc["plan"], title="Other plan"))))
        with self.assertRaisesRegex(Error, "already accepted"):
            team_plans.compare(db, self.local, key, wrong)
        with self.assertRaisesRegex(Error, "Cannot read"):
            team_plans.compare(db, self.local, key, first.parent / "missing")
        team_batches.receive(db, self.local, key, wrong.read_bytes())
        self.assertEqual(
            team_plans.compare(db, self.local, key, first),
            dict(schema=team_plans.COMPARISON, status="conflict"),
        )

    def test_rename_without_status_change_keeps_names_private(self):
        before = self.run_plan()["plan"]
        group, child = before["tasks"]
        after = dict(before, tasks=[group, dict(child, name="New wording", milestone="M2")])
        diff = team_plans.changes(before, after)
        self.assertEqual(diff["items"], [dict(id=2, change="updated", fields=["milestone", "name"])])
        self.assertNotIn(child["name"], str(diff))
        self.assertNotIn("New wording", str(diff))
        self.assertNotIn("M2", str(diff))

    def test_changed_plan_fields(self):
        before = self.run_plan()["plan"]
        parent, child = before["tasks"]
        after = dict(
            before,
            title="Changed title",
            tasks=[parent, dict(child, status="done", test=False), dict(child, id=3)],
            requirements=[dict(ref="dailies:invoice", tasks=[3]), dict(ref="dailies:other", tasks=[])],
        )
        diff = team_plans.changes(before, after)
        self.assertTrue(diff["title_changed"])
        self.assertEqual(diff["affected_tasks"], [2, 3])
        self.assertTrue(diff["whole_issue"])
        unchanged = team_plans.changes(before, before)
        self.assertEqual(unchanged["affected_tasks"], [])
        self.assertFalse(unchanged["whole_issue"])
        self.assertEqual(diff["requirements"], dict(added=1, removed=0, reassigned=1))
        self.assertEqual(diff["items"][0]["fields"], ["status", "test"])
        self.assertEqual(team_plans.changes(after, before)["items"][-1], dict(id=3, change="removed"))
        out = io.StringIO()
        with redirect_stdout(out):
            team_plans.display_changes(dict(diff, baseline=1, position=2, epoch=1, done=1, total=2))
        for expected in ("title changed", "todo → done", "test", "1 reassigned", "#3 · added"):
            self.assertIn(expected, out.getvalue())
        self.assertNotIn("invoice", out.getvalue())
        self.assertNotIn("Changed title", out.getvalue())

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
    def test_pickup_requires_publisher_history_in_same_snapshot(self):
        self.g.receiver()
        first = self.publish()
        grant = str(self.t.grant)
        keys = ["--recipient-key", str(self.g.reader)]
        old = team_compare.command(str(self.t.db), "publisher", grant, None, None)["code"]
        self.write("add", name="Fresh work")
        second = self.publish()
        code = team_compare.command(str(self.t.db), "publisher", grant, None, None)["code"]

        def receive(file):
            with redirect_stdout(io.StringIO()):
                cli.main(["team-receive", "--grant", grant, *keys, "--file", str(file)])

        def checked(value, text=False):
            return self.run_plan("pickup", extra=[*keys, "--expect-stream", value], text=text)

        with patch.dict(os.environ, DAILIES_DB=str(self.g.w)):
            receive(first)
            with self.assertRaisesRegex(Error, "behind"):
                checked(code)
            self.assertTrue(checked(old)["stream_checked"])
            receive(second)
            self.assertNotIn("stream_checked", self.run_plan("pickup", extra=keys))
            self.assertIn("Publisher position and history matched", checked(code, True))
            result = checked(code)
            self.assertTrue(result["stream_checked"])
            self.assertFalse(result["pin_checked"])
            self.assertEqual(result["items"][-1]["name"], "Fresh work")
            self.assertNotIn(code, json.dumps(result))
            prefix, tag, digest = code.rsplit("-", 2)
            for bad, reason in [
                (old, "ahead"),
                ("bad", "opposite side"),
                (code.replace("dc1-p-", "dc1-r-"), "opposite side"),
                (f"{prefix}-{'0' * 32}-{digest}", "wrong-grant"),
                (f"{prefix}-{tag}-{'0' * 64}", "different"),
            ]:
                with self.subTest(reason=reason), self.assertRaisesRegex(Error, reason):
                    checked(bad)
            with self.assertRaisesRegex(Error, "only with pickup"):
                self.run_plan("show", extra=[*keys, "--expect-stream", code])
            with (
                patch(
                    "dailies.team_grants.read_grant", side_effect=[self.t.grant.read_bytes(), b"changed"]
                ),
                self.assertRaises(Error),
            ):
                checked(code)

    @unittest.skipUnless(find_spec("sqlcipher3"), "Requires SQLCipher")
    def test_protected_receipt_and_withdrawal(self):
        self.g.receiver()
        self.g.copy.write_bytes(self.t.grant.read_bytes())
        self.assertIn("Plan details enabled", self.g.check(self.prepared["digest"], text=True))
        initial_pin = self.run_plan()["plan"]["pin"]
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

        def compare(file=first, text=False):
            return self.run_plan("compare", text=text, extra=[*keys, "--baseline", str(file)])

        with patch.dict(os.environ, DAILIES_DB=str(self.g.w)):
            receive()
            self.assertEqual(show()["status"], "empty")
            receive(second)
            self.assertEqual(show()["status"], "gap")
            self.assertEqual(
                self.run_plan("pickup", extra=keys), dict(schema=team_plans.PICKUP, status="gap")
            )
            self.assertEqual(compare(), dict(schema=team_plans.COMPARISON, status="gap"))
            self.assertIn("withheld", show(True))
            self.assertEqual(receive(first)["cursor"], 2)
            self.assertEqual(show()["plan"], latest["plan"])
            self.assertIn("Read only", show(True))
            args = [*keys, "--expect-pin", latest["plan"]["pin"]]
            pickup = self.run_plan("pickup", extra=args)
            self.assertTrue(pickup["pin_checked"])
            self.assertEqual([t["id"] for t in pickup["items"]], [2, 3])
            self.assertIn("Pin matched", self.run_plan("pickup", extra=args, text=True))
            with self.assertRaisesRegex(Error, "pin mismatch"):
                self.run_plan("pickup", extra=[*keys, "--expect-pin", initial_pin])
            with (
                patch(
                    "dailies.team_grants.read_grant", side_effect=[self.t.grant.read_bytes(), b"changed"]
                ),
                self.assertRaisesRegex(Error, "Grant changed"),
            ):
                self.run_plan("pickup", extra=keys)
            original_pickup = team_plans.pickup

            def late_pickup(*args):
                result = original_pickup(*args)
                stack.enter_context(
                    patch("dailies.team_progress.time.time", return_value=self.local["expires"])
                )
                return result

            with (
                ExitStack() as stack,
                patch("dailies.team_plans.pickup", side_effect=late_pickup),
                self.assertRaisesRegex(Error, "Expired progress grant"),
            ):
                self.run_plan("pickup", extra=keys)
            diff = compare()
            self.assertEqual((diff["baseline"], diff["position"], diff["epoch"]), (1, 2, 1))
            self.assertEqual(diff["items"], [dict(id=3, change="added", status="todo")])
            self.assertTrue(diff["pin_changed"])
            self.assertNotIn("Verify totals", str(diff))
            self.assertIn("Plan pin changed", compare(text=True))
            self.assertIn("No visible plan changes", compare(second, True))
            with (
                patch(
                    "dailies.team_grants.read_grant", side_effect=[self.t.grant.read_bytes(), b"changed"]
                ),
                self.assertRaisesRegex(Error, "Grant changed"),
            ):
                compare()
            original = team_plans.changes

            def expire(before, after):
                result = original(before, after)
                stack.enter_context(
                    patch("dailies.team_progress.time.time", return_value=self.local["expires"])
                )
                return result

            with (
                ExitStack() as stack,
                patch("dailies.team_plans.changes", side_effect=expire),
                self.assertRaisesRegex(Error, "Expired progress grant"),
            ):
                compare()
            self.assertEqual(receive(first)["cursor"], 2)
            self.assertEqual(show()["position"], 2)
            with closing(Store(self.g.w).db) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT count(body) FROM progress_batches").fetchone()[0], 1)
            self.t.grant.write_text(json.dumps(dict(self.local, enabled=False, epoch=2)))
            self.assertEqual(receive()["status"], "suspended")
            self.assertEqual(show()["status"], "suspended")
            self.assertEqual(
                self.run_plan("pickup", extra=keys), dict(schema=team_plans.PICKUP, status="suspended")
            )
            self.assertEqual(compare(), dict(schema=team_plans.COMPARISON, status="suspended"))
            self.t.grant.write_bytes(self.g.copy.read_bytes())
            with self.assertRaisesRegex(Error, "different|current|Reconcile|Run"):
                show()
