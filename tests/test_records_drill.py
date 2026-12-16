import itertools
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tools import records_drill as drill


class SyntheticRecords(unittest.TestCase):
    def test_restart(self):
        recover = drill._recover

        def check_isolation(path):
            self.assertEqual(list(path.parent.iterdir()), [path])
            return recover(path)

        with patch.object(drill, "_recover", side_effect=check_isolation) as check:
            result = drill.exercise()
        check.assert_called_once()
        self.assertEqual(result["reconstructed"], 3)
        self.assertEqual(result["remaining_hold"], "held")
        self.assertEqual(result["all_holds_released"], "needs owner review")
        self.assertEqual(result["late_conflict"], "retain")

    def test_missing_archive_is_not_recreated(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "missing.db"
            with self.assertRaises(sqlite3.OperationalError):
                drill._recover(path)
            self.assertFalse(path.exists())

    def test_review_rechecks_another_writers_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "archive.db"
            with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(path)) as writer:
                drill.initialize(db)

                def decide(expected=1, due=True):
                    return drill.disposition(db, expected, due=due, reopened=False)

                self.assertEqual(decide(0), "retain")
                self.assertEqual(decide(), "retain")
                drill.receive(writer, "archive", "folder", drill.ROUTES, 1, "first")
                self.assertEqual(decide(due=False), "retain")
                self.assertEqual(decide(), "needs owner review")
                self.assertEqual(decide(2), "retain")
                with writer:
                    writer.execute("INSERT INTO holds VALUES ('legal')")
                self.assertEqual(decide(), "held")
                with writer:
                    writer.execute("DELETE FROM holds")
                drill.receive(writer, "archive", "relay", drill.ROUTES, 1, "conflict")
                self.assertEqual(decide(), "retain")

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
                        drill.disposition(db, 3, due=True, reopened=False), "needs owner review"
                    )
                    self.assertEqual(drill.disposition(db, 3, due=True, reopened=True), "retain")
                    drill.receive(db, "archive", "direct", drill.ROUTES, 2, "different")
                    state = drill.reconstruct(db, "archive", 3)
                    self.assertEqual(state["conflicts"], [2])
                    self.assertIsNone(state["history"])
                    self.assertEqual(drill.disposition(db, 3, due=True, reopened=False), "retain")
                    with self.assertRaises(ValueError):
                        drill.reconstruct(db, "archive", 2)
                finally:
                    db.close()
