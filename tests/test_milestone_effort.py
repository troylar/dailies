"""The same unfinished leaf must cost the same in each projection."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, web
from dailies.milestone_view import effort
from dailies.milestones import Project
from dailies.storage import Store
from dailies.tracker import IDLE


class MilestoneEffort(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test.db"
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.project = Project(self.store, "Atlas")
        self.now = 100000
        self.seed("A", [120, 180, 240])
        self.write("A", "add", name="Other goal")
        goals = [
            dict(id=uid, name=uid, goal="Complete " + uid, tasks={"A": [n]})
            for uid, n in (("first", 4), ("last", 5))
        ]
        self.project.run(
            "draft",
            document=dict(version=1, project="Atlas", milestones=goals),
            now=self.now,
            user="Riley",
            agent="planner",
        )
        self.project.run("apply", draft="v1", now=self.now, user="Riley", agent="planner")

    def write(self, key, kind, **data):
        self.store.write(key, kind, "builder", now=self.now, **data)

    def seed(self, key, times):
        self.write(key, "plan", title=key, project="Atlas")
        for n, seconds in enumerate(times, 1):
            self.write(key, "add", name=str(n))
            self.write(key, "start", id=n)
            self.now += seconds
            self.write(key, "done", id=n)
        self.write(key, "add", name="Queued")

    def read(self):
        return self.project.run(now=self.now)

    def test_split_and_independent_issues(self):
        report = self.read()
        for group in report["milestones"]:
            self.assertEqual(group["forecast"]["serial"], [120, 180, 240])
        for key in ("serial", "parallel"):
            self.assertEqual(report["forecast"][key], [240, 360, 480])
        self.assertEqual(effort(report["forecast"]), "Task time · 4m 00s–8m 00s")
        self.seed("B", [300, 360, 420])
        report = self.read()
        self.assertIn("sequential", effort(report["forecast"]))
        self.assertEqual(report["forecast"]["serial"], [540, 720, 900])
        self.assertEqual(report["forecast"]["parallel"], [300, 360, 480])
        for mode, field in (("briefing", "briefing"), ("portfolio", "overview")):
            body = web.view(self.path, f"view={mode}&project=Atlas", None, True, sample_time=self.now)[2][
                field
            ]
            data = body.get("plan", body)
            self.assertEqual(data["forecast"], report["forecast"])
            self.assertEqual(
                data["groups" if mode == "portfolio" else "goals"][0]["forecast"],
                report["milestones"][0]["forecast"],
            )

    def test_briefing_matches_browser(self):
        self.enterContext(patch.dict(os.environ, DAILIES_DB=str(self.path)))
        self.enterContext(patch("dailies.storage.time.time", return_value=self.now))
        args = ["briefing", "--project", "Atlas", "--days", "7"]
        for held in (False, True):
            if held:
                self.write("A", "wait", id=4, detail="Review")
            brief = web.view(
                self.path, "view=briefing&project=Atlas&days=7", None, True, sample_time=self.now
            )[2]["briefing"]
            with redirect_stdout(io.StringIO()) as out:
                cli.main([*args, "--json"])
            report = json.loads(out.getvalue())
            for field in ("overall", "goals", "forecast", "counts"):
                self.assertEqual(report[field], brief[field])
            self.assertEqual(len(report["goals"]), 3)
            with redirect_stdout(io.StringIO()) as out:
                cli.main(args)
            text = out.getvalue()
            self.assertIn("Tasks · 3/5 done · 60%", text)
            self.assertIn("Delivery unknown · 1 without stages", text)
            self.assertIn("first · 0/1 done", text)
            self.assertIn("On hold" if held else "4m 00s–8m 00s", text)

    def test_clock_pause_wait_and_retired_scope(self):
        self.write("A", "start", id=4)
        self.now += 30
        self.assertEqual(self.read()["forecast"]["serial"], [210, 330, 450])
        self.now += IDLE
        self.assertEqual(self.read()["forecast"]["gaps"], {"Stale task": 1})
        self.write("A", "suspend")
        self.assertEqual(self.read()["forecast"]["gaps"], {"Paused": 1})
        self.write("A", "resume")
        self.write("A", "wait", id=4, detail="Review")
        report = self.read()
        self.assertIsNone(report["forecast"]["serial"])
        self.assertEqual(report["forecast"]["gaps"], {"On hold": 1})
        self.assertEqual(report["milestones"][1]["forecast"]["serial"], [120, 180, 240])
        self.write("A", "drop", id=4)
        report = self.read()
        self.assertIn("Review changed scope", effort(report["forecast"]))
        self.assertIsNone(report["forecast"]["parallel"])

    def test_subsecond_and_unplanned(self):
        self.seed("B", [0.1, 90, 120])
        report = self.read()
        self.assertEqual(report["forecast"]["gaps"], {"Learning": 1})
        self.assertIsNone(report["forecast"]["serial"])
        self.write("C", "plan", title="Missing", project="Atlas")
        self.assertIn("without tasks", effort(self.read()["forecast"]))
