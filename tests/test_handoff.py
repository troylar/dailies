"""Handoff drafts must survive local restore and omit unselected information."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, handoff, recovery, web
from dailies.milestones import Project
from dailies.storage import Store
from dailies.tracker import Error


class Handoff(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "demo.db"
        self.enterContext(
            patch.dict(
                os.environ,
                DAILIES_DB=str(self.path),
                DAILIES_CONTINUITY="1",
                DAILIES_SESSION="",
                DAILIES_FEATURE="",
            )
        )
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.write("plan", title="Portal", project="Site")

    def write(self, action, **opts):
        self.store.write("A", action, "Codex", user="Sam", **opts)

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(["handoff", "A", *args])
        return out.getvalue()

    def draft(self, *args):
        return json.loads(self.command("--json", *args))

    def apply(self, uid, ids):
        goal = dict(id=uid, name="Ship", goal="private plan goal", tasks={"A": ids})
        project = Project(self.store, "Site")
        plan = dict(project.run("export"), milestones=[goal])
        draft = project.run("draft", document=plan, user="Dev", agent="Tool")
        project.run("apply", draft=draft["draft"], user="Dev", agent="Tool")

    def test_remaining_at_selected_pin(self):
        def check(*args):
            report = self.draft("--remaining", *args)
            query = "view=handoff&key=A&remaining=1&pin=" + report["pin"]
            view = web.view(self.path, query, None, False)[2]
            self.assertEqual(view["pin"], report["pin"])
            self.assertEqual(view["outdated"], report["outdated"])
            for field in ("tasks", "title", "done", "total", "delivery", "remaining"):
                self.assertEqual(view["remaining"][field], report["draft"][field])
            return report["draft"]

        self.assertEqual(check()["total"], 0)
        self.assertIn("No tasks planned", self.command("--remaining"))
        self.write("add", name="Release")
        self.write("add", name="Checks", parent=1)
        self.write("add", name="Verify", parent=2, test=True)
        self.write("add", name="Publish")
        self.write("note", detail="private note")
        pin = self.draft()["pin"]
        self.write("result", id=3, outcome="pass")
        self.assertEqual([t["id"] for t in check("--pin", pin)["tasks"]], [1, 2, 3, 4])
        self.assertIn(" · Test", self.command("--remaining", "--pin", pin))
        self.assertEqual([t["id"] for t in check()["tasks"]], [4])
        self.assertEqual(len(self.draft()["draft"]["tasks"]), 4)
        self.write("done", id=4)
        self.assertEqual(check()["remaining"], 0)
        self.assertIn("0 left", self.command("--remaining"))
        self.assertIn("Delivery unconfirmed", self.command("--remaining"))
        with self.assertRaises(Error):
            web.view(self.path, "view=handoff&key=A&remaining=1&pin=bad", None, False)

    def test_planning(self):
        self.write("session", operation="start", session="private session")
        self.write("note", detail="private context")
        self.write("roadmap", priority="P1", field=["cost=private"])
        seq = self.store.latest_sequence()
        pin = self.draft()["pin"]
        text = self.command()
        self.assertIn("Planning · no tasks", text)
        self.assertIn("Priority P1", text)
        self.assertNotIn("private", text)
        self.assertEqual(seq, self.store.latest_sequence())
        self.write("note", detail="private note")
        self.assertFalse(self.draft("--pin", pin)["outdated"])
        self.assertNotIn("private", str(self.draft()))
        self.write("add", name="First task")
        self.assertEqual(self.draft("--pin", pin)["delta"]["added"], [1])
        text = self.command("--pin", pin)
        self.assertIn("Added tasks · #1", text)
        self.assertNotIn("Roadmap changed", text)
        self.assertNotIn("Pull requests changed", text)
        self.assertIn("No approved milestone plan", self.command())
        for token in ("wrong", pin[:-1] + ("1" if pin[-1] == "0" else "0"), pin.replace("-0-", "-99-")):
            with self.assertRaises(Error):
                handoff.preview(self.store, "A", token)
        with self.assertRaises(Error):
            handoff.preview(self.store, "unknown")
        with patch.dict(os.environ, DAILIES_CONTINUITY="0"), self.assertRaises(Error):
            web.view(self.path, "view=handoff&key=A", None, False)

    def test_pinned_diff(self):
        self.write("add", name="Create", milestone="Design")
        self.write("add", name="Remove")
        self.write("pr", ref="demo/site#3", head="a" * 40, status="approved", detail="private")
        self.write("pr", ref="https://example.org/pull/3?private", status="closed")
        self.apply("pilot", [2])
        old = self.draft()
        pin = old["pin"]
        self.assertIn("#2 under #1", self.command())
        self.assertNotIn("private", str(old))
        self.write("pr", ref="demo/site#3", head="b" * 40, status="open")
        self.write("roadmap", rank=200)
        self.write("done", id=2)
        self.write("drop", id=3, detail="private")
        self.write("add", name="New")
        self.apply("release", [2, 4])
        self.write("done", id=4)
        self.write("stages", names=["ship"])
        self.write("stage", name="ship")
        diff = self.draft("--pin", pin)
        self.assertEqual(diff["draft"], old["draft"])
        self.assertTrue(diff["outdated"])
        self.assertEqual(
            diff["delta"],
            dict(
                added=[4],
                removed=[3],
                changed=[2],
                milestone_changed=True,
                roadmap_changed=True,
                delivery_changed=True,
                prs_changed=True,
            ),
        )
        self.assertIn("b" * 40, self.command("--pin", pin))
        self.assertNotIn("private", str(diff))
        backup = self.path.with_name("restore.db")
        recovery.snapshot(self.path, backup, restore=True)
        data = web.view(backup, "view=handoff&key=A&pin=" + pin, None, False)[2]
        self.assertEqual(data["text"], handoff.render(old))
        self.assertEqual(data["comparison"], handoff.comparison(diff))
        self.assertEqual(data["pin"], pin)
