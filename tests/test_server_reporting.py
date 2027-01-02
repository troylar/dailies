"""dailies time and dailies server report, from a connected computer and from a CI job."""

import io
import json
import os
import signal
import subprocess
import sys
import threading
import time
import unittest
from contextlib import closing, redirect_stderr
from unittest.mock import patch

from dailies import connected, reporting
from dailies.outbox import Outbox
from dailies.tracker import Error

try:
    from tests.test_server_macs import URL, Computer
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

OK = (sys.executable, "-c", "pass")
FAILS = (sys.executable, "-c", "raise SystemExit(3)")


class Reporting(Computer):
    def setUp(self):
        super().setUp()
        self.connect()

    def journal(self):
        entries = self.work.journal(self.olive, "Portal")["entries"]
        return [row for row in entries if row["kind"].startswith(("test.", "ci."))]

    def running(self):
        return self.work.runs(self.olive, "Portal")["runs"]

    def repository(self):
        self.git("init", "-q", "-b", "invite-link")
        self.git("-c", "user.name=a", "-c", "user.email=a@x", "commit", "-qm", "x", "--allow-empty")

    def git(self, *args):
        subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", "-C", str(self.home), *args],
            check=True,
            capture_output=True,
        )

    def test_time_reports_a_run_of_a_server_issue(self):
        self.repository()
        self.run_cli("time", "P-1", "unit tests", "--", *OK)
        self.run_cli("time", "P-1", "lint", "--", *FAILS, code=3)
        first, second, third, fourth = self.journal()
        self.assertEqual(
            (first["kind"], first["issue"]["key"], first["branch"], first["worktree"]["name"]),
            ("test.started", "P-1", "invite-link", self.home.name),
        )
        self.assertEqual((second["result"], second["data"]["name"]), ("passed", "unit tests"))
        self.assertEqual((fourth["result"], fourth["data"]["exit"]), ("failed", 3))
        self.assertEqual(self.running(), [])
        sent = json.dumps(self.seen)
        self.assertNotIn(str(self.home), sent)
        self.assertNotIn(sys.executable, sent)

    def test_what_the_server_cannot_keep_is_refused_before_anything_runs(self):
        for text, args in (
            ("--task is not available", ("time", "P-1", "x", "--task", "1", "--", *OK)),
            ("--lane is not available", ("time", "P-1", "x", "--lane", "b", "--", *OK)),
            ("Supply a command", ("time", "P-1", "x")),
        ):
            with self.subTest(text):
                self.refuses(text, *args)
        self.assertEqual(self.journal(), [])

    def test_time_on_this_computers_own_issue_stays_here(self):
        self.run_cli("plan", "L-1", "Local work", "--project", "Home")
        self.run_cli("time", "L-1", "x", "--", *OK)
        self.assertEqual(self.journal(), [])
        # A computer that never connected anything has nothing to ask.
        missing = str(self.home / "none.db")
        self.assertIsNone(connected.time_command(missing, "L-1", {}, []))

    def test_an_hour_offline_keeps_the_true_times(self):
        began = self.server.time
        self.json("show", "P-1")
        self.fault = "down"
        self.run_cli("time", "P-1", "unit tests", "--", *OK)
        self.assertEqual(self.journal(), [])
        self.fault = None
        self.server.time += 3600
        real = time.time
        with patch.object(connected.time, "time", lambda: real() + 3600):
            self.run_cli("server", "send")
            self.run_cli("server", "send")
        started, finished = self.journal()
        self.assertEqual((finished["result"], len(self.journal())), ("passed", 2))
        self.assertLess(abs(self.seconds(started["started"]) - began), 60)
        self.assertLess(abs(self.seconds(finished["finished"]) - began), 60)
        self.assertEqual(self.running(), [])

    def seconds(self, moment):
        from datetime import datetime

        return datetime.fromisoformat(moment.replace("Z", "+00:00")).timestamp()

    def test_a_long_command_says_it_is_alive(self):
        beats = []

        def send(tool, arguments, *, keep=False):
            beats.append(tool)

        slow = (sys.executable, "-c", "import time; time.sleep(0.5)")
        with redirect_stderr(io.StringIO()):
            self.assertEqual(reporting.wrap(list(slow), send, "slow", every=0.1), 0)
        self.assertEqual((beats[0], beats[-1]), ("run_start", "run_finish"))
        self.assertIn("run_heartbeat", beats)

    def test_a_sign_of_life_waits_until_it_is_due(self):
        beats = []

        class Child:
            waits = 3

            def wait(self, timeout=None):
                if self.waits:
                    self.waits -= 1
                    raise subprocess.TimeoutExpired("x", timeout)
                return 0

        def send(tool, arguments, *, keep=False):
            beats.append(tool)

        with redirect_stderr(io.StringIO()):
            reporting.wrap(["x"], send, "x", spawn=lambda argv: Child(), every=2)
        self.assertEqual(beats, ["run_start", "run_heartbeat", "run_finish"])

    def test_signs_of_life_are_at_least_a_minute_apart_at_slightly_random_moments(self):
        self.assertGreaterEqual(reporting.EVERY, 60)
        waits = {reporting.pause(reporting.EVERY) for _ in range(20)}
        self.assertGreater(len(waits), 1)
        self.assertTrue(all(reporting.EVERY <= each <= reporting.EVERY * 1.25 for each in waits))

    def test_a_stopped_command_is_reported_as_cancelled(self):
        sent = []

        class Child:
            def __init__(self, argv, waits):
                self.waits, self.dead, self.killed = waits, False, False

            def wait(self, timeout=None):
                if self.waits:
                    raise self.waits.pop(0)
                return -15

            def poll(self):
                return None

            def terminate(self):
                self.dead = True

            def kill(self):
                self.killed = True

        def send(tool, arguments, *, keep=False):
            sent.append(arguments.get("result"))

        for waits in (
            [KeyboardInterrupt()],
            [KeyboardInterrupt(), subprocess.TimeoutExpired("x", 5)],
        ):
            with self.subTest(waits), redirect_stderr(io.StringIO()):
                code = reporting.wrap(
                    ["x"], send, "x", spawn=lambda argv, waits=waits: Child(argv, list(waits))
                )
                self.assertEqual((code, sent[-1]), (130, "cancelled"))

        def stopped(argv):
            os.kill(os.getpid(), signal.SIGTERM)
            return Child(argv, [])

        before = signal.getsignal(signal.SIGTERM)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(reporting.wrap(["x"], send, "x", spawn=stopped), 143)
        self.assertEqual((sent[-1], signal.getsignal(signal.SIGTERM)), ("cancelled", before))

    def test_a_command_stopped_while_its_start_is_reported_never_starts(self):
        sent, spawned = [], []

        def send(tool, arguments, *, keep=False):
            sent.append((tool, arguments.get("result")))
            if tool == "run_start":
                os.kill(os.getpid(), signal.SIGTERM)

        with redirect_stderr(io.StringIO()):
            code = reporting.wrap(["x"], send, "x", spawn=spawned.append)
        self.assertEqual((code, spawned, sent[-1]), (143, [], ("run_finish", "cancelled")))

    def test_a_command_killed_by_a_signal_or_missing_has_failed(self):
        def send(tool, arguments, *, keep=False):
            if tool == "run_finish":
                found.append(arguments["data"]["exit"])
            raise Error("busy")

        found = []
        kill = [sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"]
        with redirect_stderr(io.StringIO()) as said:
            self.assertEqual(reporting.wrap(kill, send, "k"), 137)
            self.assertEqual(reporting.wrap(["no-such-command-here"], send, "n"), 127)
        self.assertEqual(found, [137, 127])
        self.assertEqual(said.getvalue().count("not reported: busy"), 2)

    def test_off_the_main_thread_and_with_nothing_left_to_stop(self):
        sent = []

        def send(tool, arguments, *, keep=False):
            sent.append(arguments.get("result"))

        def interrupted(argv):
            raise KeyboardInterrupt

        with redirect_stderr(io.StringIO()):
            worker = threading.Thread(target=reporting.wrap, args=(list(OK), send, "x"))
            worker.start()
            worker.join()
            self.assertEqual(sent[-1], "passed")
            self.assertEqual(reporting.wrap(["x"], send, "x", spawn=interrupted), 130)
        self.assertEqual(sent[-1], "cancelled")

    def test_a_connected_computer_sends_a_sign_of_life(self):
        with closing(Outbox(self.path)) as box, closing(connected.Desk(box, self.path)) as desk:
            send = connected.sender(desk, box.connection("Portal"))
            send("run_start", dict(run="r1", name="x"), keep=True)
            self.server.time += 700
            self.assertTrue(self.running()[0]["quiet"])
            send("run_heartbeat", dict(run="r1"))
        self.assertFalse(self.running()[0]["quiet"])

    def test_where_this_is(self):
        self.assertEqual(reporting.here(str(self.home)), {})
        self.repository()
        self.assertEqual(
            reporting.here(str(self.home)), dict(worktree=self.home.name, branch="invite-link")
        )
        self.git("checkout", "-q", "--detach")
        self.assertEqual(reporting.here(str(self.home)), dict(worktree=self.home.name))
        with patch.object(reporting.subprocess, "run", side_effect=OSError):
            self.assertEqual(reporting.here(), {})

    def test_a_project_this_computer_never_connected_is_named(self):
        args = ("server", "report", "--project", "Secret", "--id", "1", "--result", "passed")
        self.refuses("is not connected here", *args)

    def test_this_computer_reports_a_result_over_its_connection(self):
        said = self.run_cli("server", "report", "--project", "Portal", "--id", "1:1", "--result", "passed")
        self.assertIn("Reported passed to Portal", said)
        self.run_cli("server", "report", "--project", "Portal", "--name", "build", "--", *OK)
        self.assertEqual(
            [row["kind"] for row in self.journal()], ["ci.finished", "test.started", "test.finished"]
        )


class Job(Computer):
    """A CI job has the address, the project and a results-only key in its environment."""

    def setUp(self):
        super().setUp()
        _, secret = self.access.add_key(self.olive, "ci", ["Portal"], results_only=True)
        env = dict(DAILIES_SERVER=URL, DAILIES_PROJECT="Portal", DAILIES_KEY=secret)
        self.enterContext(patch.dict(os.environ, env))
        self.secret = secret

    def journal(self):
        return self.work.journal(self.olive, "Portal")["entries"]

    def test_the_same_result_twice_adds_one_entry(self):
        args = ("server", "report", "--id", "3318:1", "--result", "passed", "--name", "tests")
        before = len(self.journal())
        first = self.json(*args, "--commit", "4f2a9c1", "--link", "https://ci.example.com/3318")
        second = self.json(*args, "--commit", "4f2a9c1", "--link", "https://ci.example.com/3318")
        self.assertEqual((first, len(self.journal())), (second, before + 1))
        self.assertEqual((self.journal()[-1]["source"], self.journal()[-1]["basis"]), ("ci", "ci"))
        self.assertFalse(os.path.exists(self.path))

    def test_a_job_wraps_a_command_with_a_key_file(self):
        secret = self.home / "key"
        secret.write_text(self.secret)
        secret.chmod(0o600)
        del os.environ["DAILIES_KEY"]
        self.run_cli("server", "report", "--key-file", secret, "--id", "9:1", "--", *FAILS, code=3)
        self.assertEqual([row["kind"] for row in self.journal()][-2:], ["test.started", "test.finished"])
        self.assertEqual(self.journal()[-1]["actor"]["type"], "ci")

    def test_a_server_that_cannot_be_reached_does_not_change_the_command(self):
        self.fault = "down"
        self.run_cli("server", "report", "--", *OK)
        self.refuses("cannot be reached", "server", "report", "--id", "1", "--result", "passed")

    def test_what_is_refused(self):
        result = ("--id", "1", "--result", "passed")
        for text, args, env in (
            ("Name the project", result, dict(DAILIES_PROJECT="")),
            ("--result, or a command", (), {}),
            ("--result, or a command", (*result, "--", *OK), {}),
            ("Give --id", ("--result", "passed"), {}),
            ("Put the key", result, dict(DAILIES_KEY="")),
            ("Name the server", result, dict(DAILIES_SERVER="")),
            ("https", (*result, "--server", "http://plain.example.com"), {}),
        ):
            with self.subTest(text, env=env), patch.dict(os.environ, env):
                self.refuses(text, "server", "report", *args)


if __name__ == "__main__":
    unittest.main()
