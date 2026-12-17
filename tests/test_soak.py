import hashlib
import io
import json
import runpy
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch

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

    def test_smoke_command(self):
        with patch("sys.argv", ["soak"]), redirect_stdout(io.StringIO()) as output:
            runpy.run_path(soak.__file__, run_name="__main__")
        result = json.loads(output.getvalue())
        self.assertEqual((result["events"], result["workload"]), (200, "smoke"))

    def test_short_simulated_schedule_and_wall_clock_drift(self):
        for drift in (0, 11):
            with (
                self.subTest(drift=drift),
                patch.object(soak, "SECONDS", 1),
                patch.object(soak, "time") as clock,
                redirect_stdout(io.StringIO()) as output,
            ):
                clock.monotonic.side_effect = lambda: float(clock.sleep.call_count == 2)
                clock.time.side_effect = [100, 101 + drift]
                path = self.path.with_name(f"synthetic-{drift}.db")
                if drift:
                    with self.assertRaisesRegex(RuntimeError, "outside tolerance"):
                        soak.run(path, True)
                else:
                    result = soak.run(path, True)
                    self.assertEqual(result["elapsed_seconds"], 1)
                    self.assertEqual(result["events"], 1)
                self.assertEqual(json.loads(output.getvalue())["events"], 1)
                self.assertEqual(clock.sleep.call_args_list, [call(0), call(1)])

    def test_missing_read_and_low_reserve(self):
        with (
            patch.object(soak, "tick", return_value="missing"),
            self.assertRaisesRegex(ValueError, "Reader failed"),
        ):
            soak.run(self.path)
        with (
            patch.object(soak.shutil, "disk_usage") as usage,
            self.assertRaisesRegex(RuntimeError, "Less than 1 GiB"),
        ):
            usage.return_value.free = 1024**3 - 1
            soak.run(self.path.with_name("full.db"))
        self.assertFalse(self.path.with_name("full.db").exists())

    def test_reserve_checked_before_each_write_and_copy(self):
        for stage, successes, observed in (("workload", 2, 1), ("backup", 201, 200), ("restore", 202, 200)):
            with self.subTest(stage=stage), patch.object(soak.shutil, "disk_usage") as usage:
                progress = soak.Progress()
                usage.side_effect = [SimpleNamespace(free=soak.RESERVE * 2)] * successes + [
                    SimpleNamespace(free=soak.RESERVE - 1 if stage == "workload" else soak.RESERVE)
                ]
                path = self.path.with_name(stage + ".db")
                with self.assertRaisesRegex(RuntimeError, "Less than 1 GiB"):
                    soak.run(path, progress=progress)
                self.assertEqual((progress.stage, progress.observed_events), (stage, observed))
                self.assertLess(progress.free_bytes, progress.required_bytes)
                self.assertEqual(usage.call_count, successes + 1)
                if stage == "backup":
                    self.assertEqual(progress.required_bytes, soak.RESERVE + 2 * path.stat().st_size)

    def test_failed_command_reports_only_safe_progress(self):
        for error, code in (
            (KeyboardInterrupt(), 130),
            (OSError("private path"), 1),
            (soak.DrillFailure("schedule failed"), 1),
        ):
            with (
                self.subTest(error=error),
                patch("sys.argv", ["soak"]),
                patch.object(soak, "tick", side_effect=error),
                redirect_stdout(io.StringIO()) as output,
                redirect_stderr(io.StringIO()) as errors,
                self.assertRaises(SystemExit) as exit_code,
            ):
                soak.main()
            self.assertEqual(exit_code.exception.code, code)
            self.assertEqual(output.getvalue(), "")
            failure = json.loads(errors.getvalue())
            self.assertEqual(failure["status"], "failed")
            self.assertEqual(failure["error"], type(error).__name__)
            self.assertEqual((failure["stage"], failure["observed_events"]), ("workload", 0))
            self.assertNotIn("private path", errors.getvalue())
            self.assertEqual(
                failure.get("reason"), "schedule failed" if isinstance(error, soak.DrillFailure) else None
            )

    def test_exact_reserve_is_enough_for_writes(self):
        with patch.object(soak.shutil, "disk_usage", return_value=SimpleNamespace(free=soak.RESERVE)):
            soak.Progress().check_space(self.path.parent)

    def test_checkpoint_busy_does_not_claim_successful_restore(self):
        verify = soak.verify

        def pin_snapshot(db, count, digest):
            db.execute("PRAGMA busy_timeout=0")
            reader = self.enterContext(closing(soak.Store(self.path, read_only=True).db))
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM summaries").fetchall()
            return verify(db, count, digest)

        with (
            patch.object(soak, "verify", side_effect=pin_snapshot),
            patch.object(soak, "restore") as restore,
            self.assertRaisesRegex(RuntimeError, "Checkpoint busy"),
        ):
            soak.run(self.path)
        restore.assert_not_called()
