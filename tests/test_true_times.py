"""Late work whose time is known shows when it happened, not when it arrived."""

import time
import unittest
from unittest.mock import patch

from dailies import status_updates
from tests.test_unknown_times import LATE, Sent

HOUR = 3600


class Known(Sent):
    def project(self) -> dict:
        """The project's page, which lists finished lanes too."""
        return self.browser.get("/api/project", project="Portal").json()

    def lanes(self) -> list[dict]:
        today = self.project()["day"]
        return today["asks"] + [row for group in today["groups"] for row in group["lanes"]]

    def recent(self) -> list[dict]:
        return self.browser.get("/api/issue", project="Portal", issue="MADE-1").json()["recent"]

    def test_lanes_show_when_late_work_happened(self):
        self.send("start", "1", 600)
        self.send("done", "1", 300)
        now = time.time()
        [row] = self.lanes()
        [[start, end, _]] = row["bars"]
        self.assertAlmostEqual(start, now - 600, delta=5)
        self.assertAlmostEqual(end, now - 300, delta=5)
        self.assertAlmostEqual(row["said"][0][0], now - 300, delta=5)
        self.assertAlmostEqual(row["said"][1][0], now - 600, delta=5)

    def test_work_of_an_earlier_day_is_not_todays(self):
        self.send("start", "1", 50 * HOUR)
        self.send("done", "1", 49 * HOUR)
        self.assertEqual(self.lanes(), [])

    def test_todays_lane_does_not_list_what_happened_on_an_earlier_day(self):
        self.send("start", "1", 50 * HOUR)
        self.send("pause", "1", 49 * HOUR)
        self.send("start", "2")
        [row] = self.lanes()
        self.assertEqual([text for _, text in row["said"]], ["Started Asked"])

    def test_the_finished_chart_counts_late_work_in_the_hours_it_happened(self):
        self.send("done", "1", 3 * HOUR)
        report = self.report()
        finished = report["pictures"]["finished"]
        [bin] = [bin for bin in finished["bins"] if bin["count"]]
        self.assertLessEqual(bin["at"], report["at"] - 3 * HOUR + 5)
        self.assertGreater(bin["at"] + finished["step"], report["at"] - 3 * HOUR - 5)

    def test_recent_says_when_late_work_happened(self):
        self.send("start", "1", 600)
        newest = self.recent()[0]
        arrived = status_updates.seconds(newest["at"])
        self.assertAlmostEqual(status_updates.seconds(newest["happened_at"]), arrived - 600, delta=5)
        self.send("start", "2", LATE)
        self.assertTrue(self.recent()[0]["time_unknown"])
        self.assertNotIn("happened_at", self.recent()[0])

    def test_recent_of_work_sent_at_once_is_as_before(self):
        self.send("start", "1")
        self.assertEqual({"happened_at", "time_unknown"} & set(self.recent()[0]), set())

    def test_an_unknown_change_does_not_spread_to_one_that_arrived_in_the_same_instant(self):
        with patch("time.time", return_value=time.time()):
            self.send("wait", "2", text="Which color?", waiting_on="olive@example.com")
            self.send("start", "3", LATE)
        [need] = self.report()["now"]["needs_you"]
        self.assertNotIn("untimed", need)
        [row] = self.lanes()
        self.assertNotIn("untimed", row)
        self.assertTrue(row["gaps"])


if __name__ == "__main__":
    unittest.main()
