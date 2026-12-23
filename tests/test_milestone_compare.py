"""A release comparison changes assignment, never task status or plan history."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

from dailies import cli, milestones, policy
from dailies.storage import Store
from dailies.tracker import Error
from tests.test_milestones import goal


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "workspace.db"
        self.enterContext(patch.dict(os.environ, DAILIES_DB=str(self.path)))
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.view = milestones.Project(self.store, "Portal")
        self.store.write("W", "plan", "planner", title="Internal title", project="Portal")
        for n in range(1, 5):
            self.store.write("W", "add", "planner", name=f"Internal name {n}")
            if n != 2:
                self.store.write("W", "done", "planner", id=n)
        self.plan = self.view.run("export")
        self.plan["milestones"] = [goal("first", {"W": [1, 2]}), goal("second", {})]

    def approve(self):
        self.view.run("draft", document=self.plan)
        self.view.run("apply", draft="v1")
        self.plan = self.view.run("export")

    def compare(self, *args):
        path = self.root / "proposal.yaml"
        path.write_text(yaml.safe_dump(self.plan), encoding="utf-8")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(["milestones", "compare", "Portal", "--from", str(path), *args]), 0)
        self.assertNotIn("Internal", output.getvalue())
        return output.getvalue()

    def test_read_only_scope_expansion(self):
        self.store.write("W", "note", "planner", detail="Daily refresh", check_in=True)
        self.assertIn("Approved none", self.compare())
        self.approve()
        self.plan["milestones"][0]["tasks"]["W"] = [1, 2, 3, 4]
        history = self.view.run("history")
        text = self.compare()
        self.assertIn("1/2 · 50%", text)
        self.assertIn("3/4 · 75%", text)
        self.assertIn("2 added (2 already done)", text)
        self.assertIn("0/0 · —", text)
        result = json.loads(self.compare("--json"))
        self.assertEqual(result["before"]["left"], result["proposed"]["left"])
        self.assertEqual(result["entered"]["done"], 2)
        self.assertEqual(result["unassigned"]["proposed"]["total"], 0)
        self.assertEqual(self.view.run("history"), history)
        self.assertEqual(self.view.run()["unassigned"]["total"], 2)

    def test_selected_moves(self):
        self.approve()
        self.plan["milestones"] = [goal("new", {"W": [2]}), goal("first", {"W": [1]})]
        self.plan["milestones"][1]["name"] = "Renamed"
        text = self.compare()
        self.assertIn("First → Renamed", text)
        self.assertIn("New  →", text)
        self.assertIn("→  Removed", text)
        result = json.loads(
            self.compare("--release", "new", "--release", "first", "--release", "first", "--json")
        )
        self.assertEqual([m["id"] for m in result["milestones"]], ["new", "first"])
        self.assertEqual(result["moved"], 1)
        self.assertEqual(result["entered"]["total"], 0)
        self.assertEqual(result["before"]["total"], 2)
        self.assertEqual(result["proposed"]["total"], 2)
        self.assertEqual(json.loads(self.compare("--release", "first", "--json"))["exited"]["total"], 1)
        with self.assertRaisesRegex(Error, "Unknown milestone"):
            self.compare("--release", "absent")

    def test_stale_foreign_and_retired(self):
        self.approve()
        self.plan["source"] = "foreign"
        with self.assertRaisesRegex(Error, "different database"):
            self.compare()
        self.plan = self.view.run("export")
        self.store.write("W", "drop", "planner", id=2, detail="Not needed")
        with self.assertRaisesRegex(Error, "W #2 is not a current leaf"):
            self.compare()
        # The rest of the plan does not have to be exported again.
        self.plan["milestones"][0]["tasks"]["W"] = [1]
        self.assertIn("1 retired", self.compare())
        self.plan["base"] = "stale"
        with self.assertRaisesRegex(Error, "stale base"):
            self.compare()
        self.plan = self.view.run("export")
        self.assertIn("1 retired", self.compare())
        self.assertIsNone(json.loads(self.compare("--json"))["before"]["percent"])

    def test_no_workspace(self):
        missing = self.root / "missing.db"
        with (
            patch.dict(os.environ, DAILIES_DB=str(missing)),
            self.assertRaises((Error, policy.ConfigError)),
        ):
            self.compare()
        self.assertFalse(missing.exists())
