"""Compare the forecast against real local workflow and task histories."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dailies import web, web_forecast
from dailies.demo import forecast_demo
from dailies.storage import Store
from dailies.tracker import IDLE


class ForecastTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "forecasts.db"
        self.now = 1000000
        self.store = Store(self.path, clock=lambda: self.now)
        self.addCleanup(self.store.db.close)
        self.cache = web_forecast.ForecastHistory()

    def result(self, key="REL-17", extra=""):
        with patch("dailies.storage.time.time", return_value=self.now):
            return web.view(
                self.path, "view=forecast&key=" + key + extra, None, False, forecasts=self.cache
            )[2]["forecast"]

    def put(self, key, kind, **fields):
        self.store.write(key, kind, "Codex", user="Riley", **fields)

    def test_blocked_scenario_is_read_only_and_uses_ten_comparable_runs(self):
        forecast_demo(self.store)
        self.put("OTHER", "plan", title="Unrelated checkpoint", project="Launch checks")
        self.put("OTHER", "begin", name="package", lane="other")
        self.now += 120
        self.put("OTHER", "end", name="package", lane="other", outcome="ok")
        seq = self.store.latest_sequence()
        held = self.result()
        self.assertEqual(held["reason"], "blocked")
        self.assertTrue(held["canSimulate"])
        self.assertEqual(held["delivery"]["next"], "Review")
        scenario = self.result(extra="&hypothetical=1")
        self.assertEqual((scenario["p50"], scenario["p80"]), (24 * 60, 36 * 60))
        self.assertEqual(len({sample["key"] for sample in scenario["samples"]}), 10)
        self.assertTrue(scenario["hypothetical"])
        self.assertEqual(self.store.latest_sequence(), seq)
        with patch(
            "dailies.web_forecast.comparable_sample", side_effect=AssertionError("Replayed history")
        ):
            self.assertEqual(self.result(extra="&hypothetical=1"), scenario)
        self.put("REL-17", "add", name="Additional validation", test=True)
        revised = self.result(extra="&hypothetical=1")
        self.assertEqual(revised["reason"], "learning")
        self.assertEqual(revised["samples"], [])

    def test_nine_matches_and_elapsed_attempt_are_withheld(self):
        forecast_demo(self.store)
        # Change one completed sample's declared lane by adding a distinct step.
        self.put("REL-H01", "begin", lane="release-validation", name="cleanup")
        self.put("REL-H01", "end", lane="release-validation", name="cleanup", outcome="ok")
        estimate = self.result(extra="&hypothetical=1")
        self.assertEqual((estimate["reason"], len(estimate["samples"])), ("learning", 9))
        self.put("REL-17", "start", id=1)
        self.put("REL-17", "begin", name="smoke-test", lane="release-validation", tasks=[1])
        self.now += 30 * 60
        result = self.result(extra="&hypothetical=1")
        self.assertFalse(result["hypothetical"])
        self.assertEqual(result["spent"], 30 * 60)
        self.assertGreater(result["exhausted"], 0)
        self.assertEqual(result["reason"], "learning")
        self.now += IDLE
        self.assertEqual(self.result()["reason"], "stale")

    def test_unplanned_paused_parallel_sequence_and_complete(self):
        self.put("A", "plan", title="Checks", project="Portal")
        self.assertEqual(self.result("A")["reason"], "unplanned")
        self.put("A", "flow", lane="ci", names=["compile", "test"])
        self.put("A", "suspend")
        self.assertEqual(self.result("A")["reason"], "paused")
        self.put("A", "resume")
        self.put("A", "begin", lane="side", name="format")
        self.assertEqual(self.result("A")["reason"], "parallel")
        self.put("A", "end", lane="side", name="format", outcome="ok")
        self.put("A", "begin", lane="ci", name="test")
        self.assertEqual(self.result("A")["reason"], "sequence")
        self.put("A", "end", lane="ci", name="test", outcome="ok")
        self.assertEqual(self.result("A")["reason"], "sequence")
        self.put("A", "begin", lane="ci", name="compile")
        self.put("A", "end", lane="ci", name="compile", outcome="ok")
        self.assertEqual(self.result("A")["reason"], "complete")
        self.put("A", "flow", lane="docs", names=["render"])
        self.put("A", "flow", lane="quality", names=["review"])
        self.assertEqual(self.result("A")["reason"], "parallel")
        for lane, step in (("docs", "render"), ("quality", "review")):
            self.put("A", "begin", lane=lane, name=step)
            self.put("A", "end", lane=lane, name=step, outcome="ok")
        self.put("A", "stages", names=["Deploy"])
        self.put("A", "stage", name="Deploy", detail="Confirmed")
        self.assertTrue(self.result("A")["delivery"]["finished"])
        self.assertEqual(self.result("A")["reason"], "complete")

    def test_reordered_completion_and_running_extra_lane(self):
        self.put("X", "plan", title="History")
        names = ["a", "b", "c"]
        self.put("X", "flow", lane="ci", names=names)
        for name in ("a", "c", "b"):
            self.put("X", "begin", lane="ci", name=name)
            self.now += 10
            self.put("X", "end", lane="ci", name=name, outcome="ok")
        self.assertIsNone(
            web_forecast.comparable_sample(self.store.read("X"), "ci", names, "a", (0, 0), None)
        )
        self.put("X", "begin", lane="unplanned", name="extra")
        self.assertEqual(self.result("X")["reason"], "unplanned")

    def test_comparable_requires_complete_ordered_timing_and_matching_policy(self):
        self.put("B", "plan", title="History", project="Portal")
        self.put("B", "flow", lane="ci", names=["one", "two"])

        def sample(checkpoint="one", lane="ci", profile=None):
            return web_forecast.comparable_sample(
                self.store.read("B"), lane, ["one", "two"], checkpoint, (0, 0), profile
            )

        self.assertIsNone(sample(lane="foreign"))
        self.assertIsNone(sample(profile="superseded"))
        self.assertIsNone(sample())
        self.put("B", "begin", lane="ci", name="two")
        self.put("B", "end", lane="ci", name="two", outcome="ok")
        self.put("B", "begin", lane="ci", name="one")
        self.put("B", "end", lane="ci", name="one", outcome="ok")
        self.assertIsNone(sample("two"))
        self.assertIsNone(sample())

        self.put("C", "plan", title="Stopped history", project="Portal")
        self.put("C", "flow", lane="ci", names=["test"])
        self.put("C", "begin", lane="ci", name="test")
        self.put("C", "end", lane="ci", name="test", outcome="stopped")
        self.put("C", "begin", lane="ci", name="test")
        self.now += 60
        self.put("C", "end", lane="ci", name="test", outcome="ok")
        self.assertIsNone(
            web_forecast.comparable_sample(self.store.read("C"), "ci", ["test"], "test", (0, 0), None)
        )

        self.put("D", "plan", title="Zero-length history", project="Portal")
        self.put("D", "flow", lane="ci", names=["test"])
        self.put("D", "begin", lane="ci", name="test")
        self.put("D", "end", lane="ci", name="test", outcome="ok")
        self.assertIsNone(
            web_forecast.comparable_sample(self.store.read("D"), "ci", ["test"], "test", (0, 0), None)
        )
