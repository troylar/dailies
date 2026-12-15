import hashlib
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tools import soak


class RecoveryWorkload(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "fixture.db"

    def test_smoke_and_reuse(self):
        result = soak.run(self.path)
        self.assertEqual(result["workload"], "smoke")
        self.assertEqual(result["events"], 200)
        with self.assertRaises(FileExistsError):
            soak.run(self.path)

    def test_interruption(self):
        with (
            patch.object(soak.time, "monotonic", side_effect=[0, 0, 12]),
            patch.object(soak.time, "sleep"),
            self.assertRaisesRegex(RuntimeError, "interrupted"),
        ):
            soak.run(self.path, True)

    def test_replay_requires_contiguous_exact_events_and_projections(self):
        expected = hashlib.sha256()
        store = soak.Store(self.path)
        with closing(store.db) as db:
            for index in range(4):
                soak.tick(store, index, expected)
            digest = expected.digest()
            soak.verify(db, 4, digest)
            with self.assertRaisesRegex(ValueError, "summaries"):
                soak.restore(self.path, 4, digest, b"wrong")
            with (
                patch.object(soak.sharing, "state", return_value=(0, 0)),
                self.assertRaisesRegex(ValueError, "hold"),
            ):
                soak.restore(self.path, 4, digest, b"wrong")
            with self.assertRaisesRegex(ValueError, "Acknowledged"):
                soak.verify(db, 4, b"wrong")
            with self.assertRaisesRegex(ValueError, "Acknowledged"):
                soak.verify(db, 5, digest)
            db.execute("DELETE FROM events WHERE seq=2")
            with self.assertRaisesRegex(ValueError, "Gap"):
                soak.verify(db, 4, digest)
