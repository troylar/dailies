"""Workflow timelines use the same attempts and clocks as the local CLI."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dailies import web, web_activity
from dailies.storage import Store
from dailies.tracker import IDLE, Error


class ActivityViewTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "activity.db"
        self.now = 100000
        self.store = Store(self.path, clock=lambda: self.now)
        self.addCleanup(self.store.db.close)
        self.cache = web_activity.ActivityCache()

    def put(self, key, before, kind, **fields):
        self.store.write(key, kind, "Codex", user="Sam", now=self.now - before, **fields)

    def view(self, filters=""):
        with patch("dailies.storage.time.time", return_value=self.now):
            return web.view(self.path, "view=activity&" + filters, None, False, activity=self.cache)[2][
                "activity"
            ]

    def step(self, key, lane, before, end, outcome="ok", name="test"):
        self.put(key, before, "begin", lane=lane, name=name)
        self.put(key, end, "end", lane=lane, name=name, outcome=outcome)

    def test_overlap_retry_window_and_live_refresh(self):
        self.put("A", 4000, "plan", title="API", project="Portal", refs=["DEMO-5"])
        self.put("B", 3000, "plan", title="Package", project="Release")
        self.step("A", "integration", 3900, 3750, name="prepare")
        self.step("A", "integration", 3700, 3550, "failed")
        self.step("A", "integration", 300, 180, "failed")
        self.step("A", "integration", 160, 60)
        self.step("B", "release", 200, 100)
        self.put("B", 50, "begin", lane="release", name="publish")
        data = self.view()
        self.assertEqual(data["attemptCount"], 5)
        self.assertEqual(data["effort"], 420)
        self.assertEqual(data["activeElapsed"], 340)
        retry = next(lane for lane in data["lanes"] if lane["issue"] == "A")["attempts"]
        self.assertEqual([row["attempt"] for row in retry], [1, 2, 3])
        self.assertEqual([row["seconds"] for row in retry], [50, 120, 100])
        self.assertEqual(data["lanes"][0]["attempts"][-1]["outcome"], "running")
        scope = self.view("project=Portal&q=demo-5")
        self.assertEqual([lane["issue"] for lane in scope["lanes"]], ["A"])
        with patch.object(Store, "read", side_effect=AssertionError("Replayed unchanged issue")):
            self.assertEqual(self.view("project=Portal&q=DEMO-5"), scope)
        self.put("B", 0, "end", lane="release", name="publish", outcome="stopped", detail="Cancelled")
        self.assertEqual(self.view()["lanes"][0]["attempts"][-1]["outcome"], "stopped")
        self.assertEqual(self.view("q=no-match")["lanes"], [])
        with self.assertRaisesRegex(Error, "supported activity window"):
            self.view("hours=2")

    def test_paused_stale_and_unobserved_gaps(self):
        self.put("A", 8000, "plan", title="Integration", project="Portal")
        self.put("A", 7600, "begin", lane="long", name="tests")
        self.put("A", 2300, "suspend")
        self.put("A", 1800, "resume")
        self.put("A", 1200, "begin", lane="brief", name="checks")
        self.put("A", 900, "suspend")
        data = self.view()
        self.assertEqual([lane["attempts"][-1]["outcome"] for lane in data["lanes"]], ["paused", "paused"])
        self.assertEqual(data["effort"], 2500)
        self.assertEqual(data["activeElapsed"], 2200)
        self.put("A", 600, "resume")
        self.assertEqual(self.view()["lanes"][0]["attempts"][-1]["outcome"], "running")
        self.now += IDLE + 10
        self.assertEqual(self.view("hours=4")["lanes"][0]["attempts"][-1]["outcome"], "stale")
        self.now += IDLE + 3600
        self.assertEqual(self.view()["lanes"], [])

    def test_completed_issues_outside_window_do_not_displace_live_work(self):
        self.put("A", 4500, "plan", title="Current")
        self.put("A", 4200, "begin", lane="build", name="Check")
        for i in range(8):
            self.put(str(i), 7000, "plan", title="Old")
            self.step(str(i), "build", 6500, 6000)
        self.assertEqual(self.view()["lanes"][0]["issue"], "A")

    def test_older_lane_is_omitted_while_another_lane_runs(self):
        self.put("A", 10000, "plan", title="Overlap", project="Portal")
        self.put("A", 9800, "begin", lane="unobserved", name="plan")
        self.put("A", 30, "begin", lane="recent", name="compile")
        data = self.view()
        self.assertEqual([lane["lane"] for lane in data["lanes"]], ["recent"])

    def test_limits_page_by_issue_and_preserve_retry_numbers(self):
        self.put("A", 4000, "plan", title="Integration", project="Portal")
        for i in range(14):
            self.step("A", "tests", 3000 - 20 * i, 2990 - 20 * i, "failed")
        for i in range(5):
            self.step("A", f"check-{i}", 2300 - 20 * i, 2290 - 20 * i)
        for i in range(web_activity.ISSUES_PER_PAGE):
            self.put(f"B-{i}", 600, "plan", title="Newer issue", project="Release")
            self.step(f"B-{i}", "test", 100, 90)
        self.assertTrue(self.view()["more"])
        data = self.view("page=1")
        self.assertFalse(data["more"])
        self.assertEqual(data["omittedLanes"], 2)
        lane = data["lanes"][0]
        self.assertEqual((lane["omitted"], lane["attempts"][0]["attempt"]), (2, 3))
        self.assertEqual(len(lane["attempts"]), web_activity.ATTEMPTS_PER_LANE)

    def test_legacy_summary_and_piece_cap(self):
        self.put("A", 7600, "plan", title="Old issue", project="Portal")
        self.put("A", 7000, "begin", lane="ci", name="checks")
        for i in range(17):
            self.put("A", 500 - 20 * i, "suspend")
            self.put("A", 490 - 20 * i, "resume")
        self.put("A", 15, "end", lane="ci", name="checks", outcome="ok")
        with self.store.db:
            (body,) = self.store.db.execute("SELECT body FROM summaries WHERE feature='A'").fetchone()
            row = json.loads(body)
            del row["workflow_at"]
            self.store.db.execute("UPDATE summaries SET body=? WHERE feature='A'", (json.dumps(row),))
        data = self.view()
        attempt = data["lanes"][0]["attempts"][0]
        self.assertEqual(data["effort"], attempt["seconds"])
        self.assertEqual(data["activeElapsed"], attempt["seconds"])
        self.assertTrue(attempt["piecesOmitted"])
        self.assertEqual(len(attempt["pieces"]), web_activity.PIECES_PER_ATTEMPT)
