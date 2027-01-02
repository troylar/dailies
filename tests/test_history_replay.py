"""History written before events said who and when must replay to the same result."""

import json
import unittest
from pathlib import Path

from dailies.reports import overview, task_clock
from dailies.tracker import Feature

# Made-up history, with the results that the code from before the new keys gave for it.
FIXTURE = Path(__file__).parent / "fixtures" / "old_history.json"


class OldHistory(unittest.TestCase):
    def test_it_replays_to_the_same_statuses_counts_and_times(self):
        saved = json.loads(FIXTURE.read_text())
        feature = Feature(saved["events"])
        at = saved["events"][-1]["at"] + 3600
        replay = dict(
            overview=overview(feature, at),
            times=feature.times(at, detailed=True),
            tasks={str(i): task_clock(task, at) for i, task in feature.tasks.items()},
            spans={str(i): task.spans for i, task in feature.tasks.items()},
        )
        self.assertEqual(json.loads(json.dumps(replay)), saved["replay"])


if __name__ == "__main__":
    unittest.main()
