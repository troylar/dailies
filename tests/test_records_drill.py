import itertools
import sqlite3
import unittest

from tools import records_drill as drill


class SyntheticRecords(unittest.TestCase):
    def test_restart(self):
        self.assertEqual(drill.exercise()["remaining_hold"], "held")

    def test_paths_and_arrival_order(self):
        for routes in itertools.product(sorted(drill.ROUTES), repeat=3):
            for order in itertools.permutations([1, 2, 3]):
                db = sqlite3.connect(":memory:")
                try:
                    drill.initialize(db)
                    for seq, route in zip(order, routes, strict=True):
                        drill.receive(db, "archive", route, drill.ROUTES, seq, str(seq))
                        drill.receive(db, "archive", "folder", drill.ROUTES, seq, str(seq))
                    state = drill.reconstruct(db, "archive", 3)
                    self.assertEqual(state["history"], ["1", "2", "3"])
                    self.assertEqual(drill.reconstruct(db, "archive", 4)["missing"], [4])
                    self.assertEqual(
                        drill.disposition(db, state, due=True, reopened=False), "needs owner review"
                    )
                    self.assertEqual(drill.disposition(db, state, due=True, reopened=True), "retain")
                    drill.receive(db, "archive", "direct", drill.ROUTES, 2, "different")
                    state = drill.reconstruct(db, "archive", 3)
                    self.assertEqual(state["conflicts"], [2])
                    self.assertIsNone(state["history"])
                    self.assertEqual(drill.disposition(db, state, due=True, reopened=False), "retain")
                    with self.assertRaises(ValueError):
                        drill.reconstruct(db, "archive", 2)
                finally:
                    db.close()
