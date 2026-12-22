"""A milestone's percentage counts tasks added to its issues after approval. Figures are worked out by hand."""

import io
import json
import os
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from dailies import cli, milestone_view, web, web_overview
from dailies.dashboard import ESC
from dailies.milestones import Project
from dailies.storage import Store

START = datetime(2026, 1, 12, 9).timestamp()


class AddedTasks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "work.db"
        self.now = START
        self.enterContext(
            patch.dict(os.environ, HOME=temp.name, DAILIES_DB=str(self.path), DAILIES_USER="Riley")
        )
        self.enterContext(patch("time.time", side_effect=lambda: self.now))

    def write(self, key, action, **data):
        """Write one change, a minute after the last one."""
        self.now += 60
        store = Store(self.path)
        with closing(store.db):
            store.write(key, action, "Codex", user="Riley", **data)

    def issue(self, key, count, project="Portal", **data):
        self.write(key, "plan", title=f"Title {key}", project=project)
        for number in range(1, count + 1):
            self.write(key, "add", name=f"Task {number}", **data)

    def approve(self, export=False, **goals):
        self.now += 60
        store = Store(self.path)
        with closing(store.db):
            project = Project(store, "Portal")
            document = project.run("export")
            if not export:
                document["milestones"] = [
                    dict(id=name, name=name.title(), goal="Works", tasks=tasks)
                    for name, tasks in goals.items()
                ]
            return project.run(
                "apply", draft=project.run("draft", document=document)["draft"], user="Riley"
            )

    def cli(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            cli.main(args)
        return output.getvalue()

    def report(self):
        """Read the plan everywhere it is shown. Every place must give the same figures."""
        report = json.loads(self.cli("milestones", "show", "Portal", "--json"))
        fields = ("id", "done", "total", "percent", "added")
        shown = [{k: g[k] for k in fields} for g in report["milestones"]]
        page = web.view(self.path, "view=portfolio&project=Portal", None, False)[2]["overview"]["plan"]
        self.assertEqual([{k: g[k] for k in fields} for g in page["groups"] if g["id"]], shown)
        self.assertEqual(page["unclear"], report["unclear"])
        briefing = web.view(self.path, "view=briefing&project=Portal", None, False)[2]["briefing"]
        self.assertEqual([{k: g[k] for k in fields} for g in briefing["goals"] if g["id"]], shown)
        rollup = json.loads(
            self.cli("rollup", *sorted({t["feature"] for t in self.tasks(report)}), "--json")
        )
        self.assertEqual(rollup["total"], report["totals"]["total"])
        # Each task counts once in the project.
        groups = [*report["milestones"], report["unassigned"]]
        self.assertEqual(sum(g["total"] for g in groups), report["totals"]["total"])
        # The issue's own page splits its tasks the same way.
        for key in {t["feature"] for t in self.tasks(report)}:
            expected = {
                g["id"]: sum(t["feature"] == key for t in g["tasks"])
                for g in groups
                if any(t["feature"] == key for t in g["tasks"])
            }
            issue = json.loads(self.cli("show", key, "--json"))["milestones"]
            self.assertEqual({g["id"]: g["total"] for g in issue}, expected)
            detail = web.view(self.path, f"view=work&key={key}", None, False)[2]["issue"]["milestones"]
            self.assertEqual(detail, issue)
        return report

    def tasks(self, report):
        return [t for g in [*report["milestones"], report["unassigned"]] for t in g["tasks"]]

    def figures(self):
        return {
            g["id"]: (g["done"], g["total"], g["percent"], g["added"]) for g in self.report()["milestones"]
        }

    def test_new_tasks_lower_the_percentage(self):
        self.issue("A", 5)
        for number in range(1, 5):
            self.write("A", "done", id=number)
        self.approve(login={"A": [1, 2, 3, 4, 5]}, empty={})
        self.assertEqual(self.figures(), {"login": (4, 5, 80, 0), "empty": (0, 0, None, 0)})
        self.write("A", "add", name="Sixth")
        self.write("A", "add", name="Seventh")
        self.assertEqual(self.figures()["login"], (4, 7, 57, 2))
        self.assertIn("2 tasks added since approval", self.cli("milestones", "show", "Portal"))
        self.write("A", "done", id=6)
        self.assertEqual(self.figures()["login"], (5, 7, 71, 2))
        self.write("A", "drop", id=7, detail="Not needed")
        self.assertEqual(self.figures()["login"], (5, 6, 83, 1))
        self.assertIn("1 task added since approval", self.cli("milestones", "show", "Portal"))
        self.assertIn("Seventh", self.cli("timeline", "A"))
        # The approved plan is still the record of what was agreed.
        store = Store(self.path)
        with closing(store.db):
            (plan,) = store.db.execute("SELECT plan FROM milestone_plans").fetchone()
        self.assertEqual(json.loads(plan)[0]["tasks"], {"A": [1, 2, 3, 4, 5]})

    def test_the_next_plan_keeps_what_counts_today(self):
        self.issue("A", 2)
        self.approve(login={"A": [1, 2]})
        self.write("A", "add", name="Third")
        self.write("A", "done", id=3)
        before = self.figures()["login"]
        self.assertEqual(before, (1, 3, 33, 1))
        compared = self.cli("milestones", "export", "Portal")
        plan = self.path.with_name("plan.yaml")
        plan.write_text(compared)
        result = json.loads(self.cli("milestones", "compare", "Portal", "--from", str(plan), "--json"))
        self.assertEqual((result["before"]["percent"], result["proposed"]["percent"]), (33, 33))
        self.assertEqual((result["entered"]["total"], result["exited"]["total"]), (0, 0))
        self.approve(export=True)
        self.assertEqual(self.figures()["login"], (1, 3, 33, 0))

    def test_work_left_out_on_purpose_stays_out(self):
        self.issue("A", 3)
        self.issue("B", 1)
        self.approve(login={"A": [1, 2]})
        self.write("B", "add", name="In an issue without a milestone")
        # A part of a task that was left out is left out too.
        self.write("A", "add", parent=3, name="Part")
        report = self.report()
        self.assertEqual(self.figures()["login"], (0, 2, 0, 0))
        self.assertEqual((report["unassigned"]["total"], report["unclear"]), (3, 0))

    def test_an_issue_in_two_milestones(self):
        self.write("A", "plan", title="Shared", project="Portal")
        self.write("A", "add", name="Form", milestone="Screens")  # Group 1, task 2.
        self.write("A", "add", name="List", parent=1)  # Task 3.
        self.write("A", "add", name="Export", milestone="Reports")  # Group 4, task 5.
        self.write("A", "add", name="Print", parent=4)  # Task 6.
        self.approve(login={"A": [2, 3]}, reports={"A": [5, 6]})
        self.write("A", "add", parent=5, name="Part of the export")
        self.assertEqual(self.figures(), {"login": (0, 2, 0, 0), "reports": (0, 2, 0, 1)})
        # The rest of its group is in one milestone, so that is where it belongs.
        self.write("A", "add", parent=1, name="Search")
        self.assertEqual(self.figures(), {"login": (0, 3, 0, 1), "reports": (0, 2, 0, 1)})
        # A new group in the same place follows that rule too.
        self.write("A", "add", parent=8, name="Search by name")
        self.assertEqual(self.figures()["login"], (0, 3, 0, 1))
        # Nothing says where this one belongs, so it is flagged and counted in neither.
        self.write("A", "add", name="Something else")
        report = self.report()
        self.assertEqual((report["unclear"], report["unassigned"]["total"]), (1, 1))
        self.assertIn(
            "1 new task fits more than one milestone. Choose in the next plan.",
            self.cli("milestones", "show", "Portal"),
        )
        footer = ESC.sub("", milestone_view.screen(report, 114, 24)[0][-1])
        self.assertIn("1 to place", footer)
        self.write("A", "add", name="And another")
        self.assertIn("2 new tasks fit more than one", self.cli("milestones", "show", "Portal"))
        self.assertEqual(self.figures(), {"login": (0, 3, 0, 1), "reports": (0, 2, 0, 1)})

    def test_dropped_approved_work_still_needs_a_review(self):
        self.issue("A", 2)
        self.approve(login={"A": [1, 2]})
        self.write("A", "add", name="Third")
        self.write("A", "drop", id=2, detail="Not needed")
        report = self.report()
        self.assertEqual(self.figures()["login"], (0, 2, None, 1))
        text = self.cli("milestones", "show", "Portal")
        self.assertIn("Scope changed · 1 retired · review the plan", text)
        self.assertIn("A #2 dropped", text)
        screen = ESC.sub("", "\n".join(milestone_view.screen(report, 114, 24)[0]))
        self.assertIn("1 task added since approval", screen)
        self.assertIn("Scope changed", screen)
        self.assertIn("1 retired", screen)

    def test_an_outdated_draft_shows_the_split_it_missed(self):
        self.issue("A", 2)
        plan = dict(id="login", name="Login", goal="Works", tasks={"A": [1, 2]})
        store = Store(self.path)
        with closing(store.db):
            project = Project(store, "Portal")
            project.run("draft", document=dict(project.run("export"), milestones=[plan]))
        self.write("A", "add", parent=2, name="Part")
        text = self.cli("milestones", "diff", "Portal")
        self.assertIn("Scope changed · 1 retired · review 1 successor tasks", text)
        self.assertIn("A #2 split → #3", text)

    def test_refresh_matches_a_fresh_read(self):
        self.issue("A", 2)
        self.approve(login={"A": [1, 2]})
        cache = web_overview.MilestoneCache()

        def read(shared):
            return web.view(self.path, "view=portfolio&project=Portal", None, False, None, shared)[2]

        read(cache)
        self.write("A", "add", name="Third")
        self.assertEqual(read(cache), read(None))
        self.assertEqual(read(cache)["overview"]["plan"]["groups"][0]["total"], 3)


if __name__ == "__main__":
    unittest.main()
