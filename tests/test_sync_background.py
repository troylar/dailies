"""Team sync without an open terminal: starting, stopping, crashes, updates and assistant sessions."""

import json
import os
import signal
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from threading import Event, Thread
from unittest.mock import patch

from dailies import sync, sync_background, sync_format
from dailies.tracker import Error
from tests.test_sync import SyncCase as Base


class BackgroundCase(Base):
    def setUp(self):
        super().setUp()
        self.join()
        self.database = str(self.path("dana"))
        self.addCleanup(sync_background.stop, self.database)

    def eventually(self, check, seconds=20):
        deadline = time.monotonic() + seconds
        while not check():
            self.assertLess(time.monotonic(), deadline, "Did not happen in time")
            time.sleep(0.05)

    def background(self):
        return self.data("dana", "sync", "status")["background"]

    def make_old(self, **changes):
        """Rewrite the saved choice as if it was made some time ago."""
        path = sync_background.marker(self.database)
        path.write_text(json.dumps(json.loads(path.read_text()) | changes))
        os.utime(path, (1, 1))


class Running(BackgroundCase):
    def test_a_teammate_sees_work_without_anybody_running_sync(self):
        self.assertIn("Background  off", self.dana("sync", "status"))
        self.assertEqual(self.data("dana", "sync", "start", "--interval", "10")["result"], "started")
        self.assertEqual(self.background(), dict(wanted=True, running=True, interval=10))
        self.assertIn("Background  running, every 10 seconds", self.dana("sync", "status"))
        before = self.manifest()["revision"]
        self.dana("note", "WEB-5", "Written later")
        self.eventually(lambda: self.manifest()["revision"] > before)
        self.sam("sync", "run")
        self.assertIn("Written later", self.sam("--person", "dana", "timeline", "WEB-5"))
        self.assertIn("already running", self.dana("sync", "start", "--interval", "10"))
        self.assertIn("started, every 20 seconds", self.dana("sync", "start", "--interval", "20"))
        self.assertIn("Background sync stopped", self.dana("sync", "stop"))
        self.assertEqual(self.background(), dict(wanted=False, running=False, interval=None))
        self.assertIn("already stopped", self.dana("sync", "stop"))

    def test_a_killed_process_starts_again_with_the_next_command(self):
        started = []
        real = sync_background.subprocess.Popen

        def popen(*args, **options):
            started.append(real(*args, **options))
            return started[-1]

        with patch.object(sync_background.subprocess, "Popen", popen):
            self.dana("sync", "start")
            os.kill(started[0].pid, signal.SIGKILL)
            self.eventually(lambda: not sync_background.running(self.database))
            self.assertIn("Background  not running", self.dana("sync", "status"))
            # Not at once, so a burst of commands cannot start a burst of processes.
            self.dana("list")
            self.assertEqual(len(started), 1)
            self.make_old()
            with patch.dict(os.environ, DAILIES_SESSION="s"):
                self.dana("list")
            self.assertEqual(len(started), 1)
            self.dana("list")
            self.assertEqual(len(started), 2)
            self.eventually(lambda: sync_background.running(self.database))
            self.make_old()
            self.dana("list")
            self.assertEqual(len(started), 2)

    def test_an_updated_dailies_replaces_the_running_process(self):
        self.dana("sync", "start")
        self.make_old(version="0.0.1")
        self.dana("list")
        state = sync_background.wanted(self.database)
        self.assertEqual(state["version"], sync_background.__version__)
        self.eventually(lambda: sync_background.running(self.database))

    def test_the_process_does_not_inherit_the_session_or_the_database_choice(self):
        with (
            patch.object(sync_background.subprocess, "Popen") as popen,
            patch.dict(os.environ, DAILIES_USER="dana", DAILIES_FEATURE="WEB-5"),
        ):
            sync_background.spawn(self.database, 60)
        environment = popen.call_args.kwargs["env"]
        self.assertEqual([key for key in environment if key.startswith("DAILIES_")], [])


class Worker(BackgroundCase):
    """The loop itself, in this process."""

    def work(self, token="t", interval=10):
        path = sync_background.marker(self.database)
        path.write_text(json.dumps(dict(interval=interval, version="1", token="t")))
        thread = Thread(target=sync_background.worker, args=(self.database, token))
        thread.start()
        self.addCleanup(thread.join, 20)
        return thread

    def test_a_failed_sync_is_tried_again(self):
        done = Event()
        results = [Error("Folder away"), sqlite3.OperationalError("locked"), OSError("disk")]

        def run(path):
            if results:
                raise results.pop()
            done.set()

        with (
            patch.object(sync, "run", run),
            patch.object(sync_background, "STEP", 0.001),
            patch.object(sync_background, "MIN_INTERVAL", 0),
        ):
            thread = self.work(interval=0)
            self.assertTrue(done.wait(20))
            sync_background.stop(self.database)
            thread.join(20)
        self.assertFalse(thread.is_alive())

    def test_an_older_process_leaves_the_work_to_the_newer_one(self):
        with patch.object(sync, "run", side_effect=AssertionError):
            thread = self.work(token="older")
            thread.join(20)
        self.assertFalse(thread.is_alive())

    def test_the_newer_process_waits_for_a_long_sync_to_end(self):
        done = Event()
        with (
            patch.object(sync, "run", side_effect=lambda path: done.set()),
            patch.object(sync_background, "STEP", 0.01),
        ):
            with sync_background.lease(self.database, 0):
                thread = self.work()
                self.assertFalse(done.wait(0.3))
                self.assertTrue(thread.is_alive())
            self.assertTrue(done.wait(20))
            sync_background.stop(self.database)
            thread.join(20)

    def test_a_deleted_database_ends_the_process(self):
        with patch.object(sync, "run", side_effect=lambda path: Path(path).unlink()):
            thread = self.work()
            thread.join(20)
        self.assertFalse(thread.is_alive())


class Problems(BackgroundCase):
    def test_a_folder_and_a_sensible_interval_come_first(self):
        with self.assertRaisesRegex(Error, "at least 10"):
            self.dana("sync", "start", "--interval", "1")
        self.run_as("lee", "plan", "WEB-5", "Mine")
        with self.assertRaisesRegex(Error, "Choose a shared folder first"):
            self.run_as("lee", "sync", "start")
        for operation in ("start", "stop"):
            with (
                patch.dict(os.environ, DAILIES_SESSION="s"),
                self.assertRaisesRegex(Error, "outside a launched"),
            ):
                self.dana("sync", operation)

    def test_a_process_that_cannot_start_is_reported(self):
        with (
            patch.object(sync_background.subprocess, "Popen"),
            patch.object(sync_background, "START_WAIT", 0.1),
            self.assertRaisesRegex(Error, "did not start"),
        ):
            self.dana("sync", "start")
        self.assertFalse(self.background()["wanted"])

    def test_stopping_reports_a_sync_that_takes_long(self):
        with (
            sync_background.lease(self.database, 0),
            patch.object(sync_background, "STOP_WAIT", 0),
            self.assertRaisesRegex(Error, "stops when its current sync ends"),
        ):
            self.dana("sync", "stop")

    def test_a_command_that_was_about_to_start_it_does_not_undo_a_stop(self):
        sync_background.marker(self.database).write_text(
            json.dumps(dict(interval=60, version="1", token=sync_format.new_id()))
        )
        self.make_old()
        real = sync_background.due_again

        def pause(database):
            state = real(database)
            sync_background.marker(database).unlink(missing_ok=True)  # Somebody runs dailies sync stop.
            return state

        with (
            patch.object(sync_background, "due_again", side_effect=pause),
            patch.object(sync_background.subprocess, "Popen") as popen,
        ):
            self.dana("list")
        popen.assert_not_called()
        self.assertFalse(self.background()["wanted"])

    def test_two_commands_do_not_change_it_at_once(self):
        with (
            sync_background.lease(self.database, 0, "background-control"),
            patch.object(sync_background, "START_WAIT", 0),
            self.assertRaisesRegex(Error, "Another command"),
        ):
            self.dana("sync", "stop")

    def test_stopping_before_any_sync_is_harmless(self):
        self.assertIn("already stopped", self.run_as("sam", "sync", "stop"))
        self.run_as("lee", "plan", "WEB-5", "Mine")
        self.assertIn("already stopped", self.run_as("lee", "sync", "stop"))

    def test_a_damaged_choice_counts_as_off(self):
        path = sync_background.marker(self.database)
        for text in ("{", "[]", '{"interval": 1}', '{"interval": 60, "version": 1}', '{"interval": 60}'):
            with self.subTest(text=text):
                path.write_text(text)
                self.assertFalse(self.background()["wanted"])

    def test_a_problem_while_starting_never_disturbs_a_command(self):
        sync_background.marker(self.database).write_text(
            json.dumps(dict(interval=60, version="1", token=sync_format.new_id()))
        )
        self.make_old()
        with patch.object(sync_background.subprocess, "Popen", side_effect=OSError):
            self.assertIn("WEB-5", self.dana("list"))

    def test_a_copied_database_does_not_sync_by_itself(self):
        self.dana("sync", "start")
        copy = self.root / "copy.db"
        with closing(sqlite3.connect(self.database)) as old, closing(sqlite3.connect(copy)) as new:
            old.backup(new)
        self.assertIsNone(sync_background.wanted(str(copy)))
