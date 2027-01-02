"""Live runs: what is running, when it was last heard, and how it ended."""

import io
import threading
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from dailies import status_updates
from dailies.tracker import Error

try:
    from dailies.server import operations, serve, sqlite_projects
    from tests.test_server_backups import Home
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None


class Runs(Home):
    def setUp(self):
        super().setUp()
        secret = self.access.add_key(self.olive, "runner", ["Portal"])[1]
        self.key = self.access.use_key(secret)

    def ask(self, name, /, who=None, age=None, **arguments):
        sent = operations.Sent() if age is None else operations.Sent(age=age)
        return self.work.operate(who or self.key, "Portal", name, arguments, sent)

    def begin(self, run="r1", **more):
        return self.ask("run_start", run=run, name="unit tests", **more)

    def end(self, run="r1", result="passed", **more):
        return self.ask("run_finish", run=run, result=result, **more)

    def running(self):
        return self.ask("runs")["runs"]

    def pass_time(self, seconds):
        self.server.time += seconds

    def sweep(self):
        sqlite_projects.close_silent(self.settings.folder, self.server.clock)

    def entries(self, run="r1"):
        return [row for row in self.ask("journal", limit=200)["entries"] if row["source_id"] == run]

    def test_a_run_from_start_to_finish(self):
        first = self.begin(issue="A-1", branch="feature/x", worktree="portal-x", total=412)
        self.assertEqual((first["kind"], first["basis"], first["run"]), ("test.started", "measured", "r1"))
        self.assertEqual(first["worktree"], dict(id=None, name="portal-x"))
        self.pass_time(120)
        self.assertEqual(
            self.ask("run_heartbeat", run="r1", progress=dict(done=200, total=412)), dict(running=True)
        )
        (row,) = self.running()
        self.assertEqual(
            (row["what"], row["issue"], row["quiet"], row["progress"]),
            ("unit tests", "A-1", False, dict(done=200, total=412)),
        )
        self.assertEqual(row["who"]["type"], "agent")
        self.pass_time(60)
        last = self.end(data=dict(passed=410, failed=0, skipped=2))
        self.assertEqual(
            (last["kind"], last["result"], last["branch"]), ("test.finished", "passed", "feature/x")
        )
        self.assertEqual((last["started"], last["data"]["name"]), (first["started"], "unit tests"))
        self.assertEqual(self.running(), [])
        self.assertEqual(self.ask("run_heartbeat", run="r1"), dict(running=False))
        self.work.check_history(self.olive, "Portal")

    def test_the_same_report_sent_twice_adds_one_entry(self):
        first = self.begin()
        self.assertEqual(self.begin(), first)
        last = self.end()
        self.pass_time(5)
        self.assertEqual(self.end(), last)
        self.assertEqual(self.begin(), first)
        self.assertEqual((len(self.entries()), self.running()), (2, []))
        with self.assertRaisesRegex(Error, "ended differently"):
            self.end(result="failed")
        one = self.ask("ci_result", source_id="3318:1", result="passed")
        self.pass_time(30)
        self.assertEqual(self.ask("ci_result", source_id="3318:1", result="passed"), one)
        self.assertEqual(len(self.entries("3318:1")), 1)

    def test_a_run_killed_part_way_goes_quiet_and_is_closed_after_a_day(self):
        self.begin()
        self.pass_time(599)
        self.assertFalse(self.running()[0]["quiet"])
        self.pass_time(1)
        self.assertTrue(self.running()[0]["quiet"])
        self.pass_time(24 * 3600 - 601)
        self.sweep()
        self.assertEqual(len(self.running()), 1)
        self.pass_time(1)
        self.sweep()
        self.sweep()
        self.assertEqual(self.running(), [])
        _, closed = self.entries()
        self.assertEqual(
            (closed["sentence"], closed["result"], closed["finished"], closed["source"]),
            ("Never reported back", "unknown", None, "server"),
        )

    def test_a_laptop_closed_for_an_hour_comes_back(self):
        self.begin()
        self.pass_time(3600)
        self.assertTrue(self.running()[0]["quiet"])
        self.sweep()
        self.ask("run_heartbeat", run="r1")
        self.assertFalse(self.running()[0]["quiet"])

    def test_an_hour_offline_keeps_the_true_times(self):
        began = self.server.time
        self.pass_time(3600)
        first = self.begin(age=3600)
        self.assertTrue(self.running()[0]["quiet"])
        self.assertEqual(first["started"], self.moment(began))
        # A sign of life that was held back does not make the run look newer than it was.
        self.ask("run_heartbeat", run="r1", age=1800, progress=dict(done=1, total=2))
        self.assertTrue(self.running()[0]["quiet"])
        self.ask("run_heartbeat", run="r1", age=3000, progress=dict(done=0, total=2))
        self.assertEqual(self.running()[0]["progress"], dict(done=1, total=2))
        self.assertEqual(self.end(age=1200)["finished"], self.moment(began + 2400))

    def moment(self, seconds):
        return status_updates.utc(seconds)

    def test_a_late_finish_corrects_never_reported_back(self):
        self.begin()
        self.pass_time(25 * 3600)
        self.sweep()
        late = self.end(age=3600)
        self.assertEqual((late["kind"], late["data"]["set"]["result"]), ("correction", "passed"))
        closed = self.entries()[1]
        self.assertEqual(late["corrects"], closed["entry"])
        self.pass_time(10)
        self.assertEqual(self.end(), late)
        with self.assertRaisesRegex(Error, "ended differently"):
            self.end(result="failed")
        self.assertEqual(len(self.entries()), 3)

    def test_a_report_of_unknown_age_claims_no_time(self):
        first = self.begin(age="a while")
        self.assertIsNone(first["started"])
        self.assertTrue(self.running()[0]["quiet"])
        self.ask("run_heartbeat", run="r1", age=-1)
        self.assertTrue(self.running()[0]["quiet"])
        self.assertIsNone(self.end(age=10**9)["finished"])

    def test_a_finish_whose_start_never_arrived(self):
        found = self.end(name="lint")
        self.assertEqual((found["sentence"], found["started"]), ("lint passed", None))
        self.assertEqual(self.begin()["kind"], "test.started")
        self.assertEqual(self.running(), [])

    def test_only_who_started_a_run_moves_it(self):
        self.begin()
        for who in (self.olive, self.access.act_as("dana@example.com")):
            for name, more in (
                ("run_start", dict(name="x")),
                ("run_heartbeat", {}),
                ("run_finish", dict(result="passed")),
            ):
                with self.subTest(name=name, who=who.person):
                    with self.assertRaisesRegex(Error, "Somebody else"):
                        self.ask(name, who=who, run="r1", **more)
        self.assertEqual(len(self.running()), 1)

    def test_what_is_refused(self):
        for more, needle in (
            (dict(worktree="/Users/someone/portal"), "not a path"),
            (dict(worktree=".."), "not a path"),
            (dict(worktree="a\\b"), "not a path"),
            (dict(branch="/tmp/x"), "branch name"),
        ):
            with self.subTest(more):
                with self.assertRaisesRegex(Error, needle):
                    self.begin(**more)
        self.begin()
        for progress in (dict(done=3, total=2), dict(done=1), dict(done=True, total=2), {}):
            with self.subTest(progress):
                with self.assertRaisesRegex(Error, "done and total"):
                    self.ask("run_heartbeat", run="r1", progress=progress)

    def test_one_damaged_project_does_not_keep_the_others_open(self):
        self.begin()
        field = next(p for p in self.access.projects(self.olive) if p.name == "Field")
        (self.settings.folder / "projects" / f"{field.id}.db").write_bytes(b"damaged")
        self.pass_time(24 * 3600)
        with redirect_stdout(io.StringIO()) as said:
            self.sweep()
        self.assertIn("could not close silent runs in Field", said.getvalue())
        self.assertEqual(self.running(), [])

    def test_the_server_looks_for_silent_runs(self):
        stop = threading.Event()
        with patch.object(stop, "wait", side_effect=[False, True]):
            with patch.object(sqlite_projects, "close_silent") as close:
                serve.close_runs_forever(self.settings, stop)
        close.assert_called_once_with(self.settings.folder)


class FromCi(Home):
    """A job holds only a results-only key."""

    def setUp(self):
        super().setUp()
        secret = self.access.add_key(self.olive, "job", ["Portal"], results_only=True)[1]
        self.key = self.access.use_key(secret)

    def ask(self, name, /, **arguments):
        return self.work.operate(self.key, "Portal", name, arguments)

    def test_a_job_reports_a_run_and_reads_nothing(self):
        told = self.ask("run_start", run="job-1", name="build", issue="NOPE-1")
        self.assertEqual(set(told), {"entry", "kind", "result", "run", "source_id"})
        self.assertEqual(self.ask("run_start", run="job-1", name="build"), told)
        self.assertEqual(self.ask("run_heartbeat", run="job-1"), dict(running=True))
        done = self.ask("run_finish", run="job-1", result="passed")
        self.assertEqual(self.ask("run_finish", run="job-1", result="passed"), done)
        rows = self.work.journal(self.olive, "Portal")["entries"][-2:]
        for row in rows:
            self.assertEqual((row["source"], row["basis"], row["actor"]["type"]), ("ci", "ci", "ci"))

    def test_a_job_may_send_a_result_again_with_or_without_its_issue(self):
        report = dict(source_id="job-2", result="passed")
        told = self.ask("ci_result", **report)
        for issue in ("A-1", "NOPE-1"):
            with self.subTest(issue=issue):
                self.assertEqual(self.ask("ci_result", issue=issue, **report), told)


class Many(Home):
    """200 agents report for ten minutes while some of them die."""

    def test_no_dead_run_looks_alive_and_nothing_is_lost_or_doubled(self):
        secret = self.access.add_key(self.olive, "fleet", ["Portal"])[1]
        key = self.access.use_key(secret)

        def ask(name, /, **arguments):
            return self.work.operate(key, "Portal", name, arguments)

        start = self.server.time
        runs = [f"r{number}" for number in range(200)]
        dies = {run: 60 * (1 + number % 9) for number, run in enumerate(runs) if number % 4 == 0}
        ends = {run: 60 * (2 + number % 8) for number, run in enumerate(runs) if number % 4 == 1}
        for run in runs:
            ask("run_start", run=run, name=run)
            ask("run_start", run=run, name=run)  # A retry.
        heard = dict.fromkeys(runs, start)
        for minute in range(1, 21):
            self.server.time = start + minute * 60
            now = minute * 60
            for run in runs:
                if run in dies and now >= dies[run]:
                    continue
                if run in ends and now > ends[run]:
                    continue
                if run in ends and now == ends[run]:
                    ask("run_finish", run=run, result="passed")
                    ask("run_finish", run=run, result="passed")
                    continue
                if minute % 2 == 0:
                    ask("run_heartbeat", run=run)
                    heard[run] = self.server.time
            shown = {row["run"]: row for row in ask("runs")["runs"]}
            self.assertEqual(set(shown), {run for run in runs if run not in ends or now < ends[run]})
            for run, row in shown.items():
                silent = self.server.time - heard[run]
                self.assertEqual(row["quiet"], silent >= 600, run)
                if run in dies and now - dies[run] >= 600:
                    self.assertTrue(row["quiet"], run)
        page, entries = ask("journal", limit=200), []
        while True:
            entries += page["entries"]
            if not page["next"]:
                break
            page = ask("journal", after=page["next"], limit=200)
        kinds = [(row["kind"], row["run"]) for row in entries if row["run"]]
        self.assertEqual(len(kinds), len(set(kinds)))
        self.assertEqual(len(kinds), 200 + len(ends))
        self.work.check_history(self.olive, "Portal")


if __name__ == "__main__":
    unittest.main()
