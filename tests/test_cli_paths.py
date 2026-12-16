"""Exercise the public interface with disposable databases and controlled process outcomes."""

import argparse
import importlib
import io
import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from dailies import cli, hooks, policy
from dailies.storage import Store
from dailies.tracker import Error

CONFIG = str(Path(__file__).resolve().parents[1] / "examples" / "teams.yaml")


class CommandTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / "work.db"
        env = patch.dict(
            os.environ,
            DAILIES_DB=str(self.path),
            DAILIES_USER="Sam",
            DAILIES_CONFIG="",
            DAILIES_TEAM="",
            DAILIES_AGENT="",
            DAILIES_LANE="main",
            NO_COLOR="1",
        )
        env.start()
        self.addCleanup(env.stop)

    def cmd(self, *args, code=0, tty=False):
        out = io.StringIO()
        with (
            redirect_stdout(out),
            patch.object(out, "isatty", return_value=tty),
            patch.object(sys.stdin, "isatty", return_value=False),
        ):
            result = cli.main(args)
        self.assertEqual(result or 0, code, args)
        return out.getvalue()

    def test_importing_entrypoint_has_no_side_effects(self):
        with patch.object(cli, "entrypoint") as entry:
            importlib.import_module("dailies.__main__")
        entry.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_draft_records_tool_and_author_separately(self):
        self.cmd("plan", "W", "Draft", "--project", "Portal")
        path = self.folder / "plan.yaml"
        path.write_text(self.cmd("milestones", "export", "Portal"))
        self.cmd("milestones", "draft", "Portal", "--from", str(path), "--agent", "planner")
        row = json.loads(self.cmd("milestones", "history", "Portal", "--json"))["history"][0]
        self.assertEqual((row["author"], row["agent"]), ("Sam", "planner"))

    def test_demo_suggestions_and_snapshots_leave_no_data(self):
        self.assertIn("Demo closed", self.cmd("demo", tty=True))
        self.assertIn("ATTENTION", self.cmd("demo", "--attention", "--once"))
        self.assertIn("Profile ready", self.cmd("milestones", "watch", "--demo"))
        self.assertIn("Portal", self.cmd("milestones", "show", "--demo"))
        dest = self.folder / "report.md"
        self.cmd("publish", "GH-52", "--demo", "-o", str(dest))
        self.assertIn("Publish a client update", dest.read_text())
        self.assertFalse(self.path.exists())

    def test_info_and_filters(self):
        with patch.dict(os.environ, DAILIES_DB=":memory:"):
            self.assertIn("In memory", self.cmd("info"))
        self.cmd("plan", "W", "Draft", "--ref", "WEB-99")
        self.assertIn("up to date", self.cmd("info"))
        self.assertNotIn("Start here", self.cmd("list", "--active", tty=True))
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA user_version=999")
            self.assertIn("Update this client", self.cmd("info"))

    def test_paused_guidance_matches_allowed_commands(self):
        self.cmd("plan", "W", "Draft")
        self.cmd("pause", "W", tty=True)
        self.assertIn("dailies resume W", self.cmd("add", "W", "First", tty=True))
        self.cmd("resume", "W")
        self.cmd("start", "W", "1")
        self.assertIn("1/1 left", self.cmd("list"))
        self.cmd("wait", "W", "1", "Legal review")
        self.assertIn("Legal review", self.cmd("watch", "W", "--once"))
        self.assertIn("Legal review", self.cmd("list"))
        self.assertEqual(json.loads(self.cmd("list", "--user", "Jo", "--json")), [])
        self.assertIn("Legal review", self.cmd("attention"))
        self.assertEqual(json.loads(self.cmd("attention", "--json"))[0]["kind"], "waiting")
        self.cmd("done", "W", "1")
        self.assertIn("1 finished", self.cmd("today", "W"))

    def test_workflow_history_sessions_and_directory(self):
        self.cmd("plan", "W", "Welcome")
        self.assertIn("Start with", self.cmd("sessions", "W"))
        self.assertIn("Start with", self.cmd("activity", "W"))
        self.assertIn("Define stages", self.cmd("delivery", "W"))
        self.cmd("link", "W", "APP-42")
        self.cmd("session", "W", "start", "job", "--skill", "verify")
        self.cmd("session", "W", "pulse", "job")
        self.cmd("flow", "W", "build", "verify")
        self.cmd("begin", "W", "build")
        self.assertIn("build", self.cmd("list"))
        self.assertIn("WORKFLOW", self.cmd("show", "W"))
        self.cmd("end", "W", "build", "failed", "Timeout")
        self.assertIn("Timeout", self.cmd("activity", "W"))
        self.cmd("session", "W", "end", "job", "--tokens", "100", "--cost-usd", "0.25")
        self.assertIn("cost usd  0.25", self.cmd("sessions", "W"))
        self.cmd("pr", "W", "team/app#1", "review", "--author", "Sam")
        self.assertIn("author Sam", self.cmd("prs"))
        self.assertIn("Sam", self.cmd("users"))
        self.cmd("record", "W", "test.summary", '{"passed":12}')
        data = json.loads(self.cmd("events", "--kind", "record"))
        self.assertEqual(data["data"]["payload"], {"passed": 12})

    def test_review_requires_resolution_on_the_same_head(self):
        ref = "team/app#31"
        sha = "d" * 40
        self.assertIn("web", self.cmd("config", "--config", CONFIG))
        self.assertEqual(
            list(json.loads(self.cmd("config", "--config", CONFIG, "--team", "web", "--json"))), ["web"]
        )
        self.cmd("plan", "W", "Draft", "--config", CONFIG, "--team", "web")
        self.assertIn("Report a PR", self.cmd("gate", "W", code=1))
        self.cmd("stage", "W", "build")
        self.cmd("stage", "W", "review", "--wait", "Reviewer away")
        self.assertIn("Reviewer away", self.cmd("delivery", "W"))
        self.cmd("stage", "W", "review", "--resume")
        self.cmd("pr", "W", ref, "review", "--head", sha)
        for name, source in [
            ("tests", "ci"),
            ("accessibility", "human"),
            ("code-review", "ai"),
            ("code-review", "human"),
        ]:
            self.cmd(
                "review",
                "W",
                ref,
                name,
                "pass",
                "--source",
                source,
                "--head",
                sha,
                "--evidence",
                "Verified",
            )
        self.assertIn("AI suggestion", self.cmd("gate", "W"))
        self.cmd("pr", "W", ref, "changes")
        self.assertIn("Changes requested", self.cmd("gate", "W", code=1))
        self.cmd("pr", "W", ref, "review")
        self.assertFalse(json.loads(self.cmd("gate", "W", "--json", code=1))["passed"])
        self.assertIn("Changes requested", self.cmd("attention"))
        with self.assertRaisesRegex(Error, "checks outstanding"):
            self.cmd("stage", "W", "review")
        self.cmd("pr", "W", ref, "approved")
        self.cmd("stage", "W", "review")
        self.cmd("stage", "W", "release")
        self.assertIn("Complete", self.cmd("delivery", "W"))
        self.cmd("pr", "W", ref, "closed")
        self.assertEqual(json.loads(self.cmd("prs", "--open", "--json")), [])
        self.assertEqual(json.loads(self.cmd("gate", "W", "--json", code=1))["prs"], [])

    def test_opt_in_to_defaults_and_validate_note_targets(self):
        self.cmd("plan", "W", "Draft", "--project", "Portal")
        self.cmd("defaults", "Portal", "check", "ship")
        self.assertIn("Define stages", self.cmd("delivery", "W"))
        self.cmd("stages", "W")
        self.assertIn("Next: check", self.cmd("delivery", "W"))
        self.cmd("add", "W", "Test mail")
        self.cmd("note", "W", "Verified receipt", "--task", "1")
        with self.assertRaisesRegex(Error, "Unknown task"):
            self.cmd("note", "W", "Unknown receipt", "--task", "9")
        notes = [
            e for e in json.loads(self.cmd("timeline", "W", "--json"))["events"] if e["kind"] == "note"
        ]
        self.assertEqual([(e["id"], e["detail"]) for e in notes], [(1, "Verified receipt")])

    def test_partial_result_keeps_clock_and_progress_across_replay(self):
        self.enterContext(patch.dict(os.environ, HOME=str(self.folder), USERPROFILE=str(self.folder)))
        from dailies import web

        self.cmd("plan", "W", "Verify release")
        self.cmd("add", "W", "Release checks", "--test")
        self.cmd("start", "W", "1")

        def state():
            return json.loads(self.cmd("show", "W", "--json"))["tasks"][0]

        before = state()
        receipt = json.loads(
            self.cmd("result", "W", "1", "pass", "Build green, endurance pending", "--partial", "--json")
        )
        self.assertEqual((receipt["id"], receipt["kind"], receipt["partial_outcome"]), (1, "note", "pass"))
        self.assertNotIn("detail", receipt)
        task = state()
        for field in ("status", "started", "finished", "actor", "user", "waits", "detail"):
            self.assertEqual(task[field], before[field])
        issue = web.view(self.path, "key=W", None, False)[2]["issue"]
        self.assertEqual((issue["done"], issue["left"]), (0, 1))
        detail = "Partial check passed · Build green, endurance pending"
        self.assertIn(detail, self.cmd("timeline", "W"))
        self.assertEqual(issue["events"][0]["detail"], detail)
        # Legacy withdrawal replaces only the body. Do not duplicate the outcome.
        event = json.loads(self.cmd("timeline", "W", "--json"))["events"][-1]
        self.assertEqual(event.pop("detail"), detail)
        self.assertTrue(event["partial_check"])
        self.assertNotIn("pass", event.values())
        self.assertEqual(issue["resume"]["partial"], "#1 · " + detail)
        self.assertIsNone(issue["resume"]["evidence"])
        self.assertIn(detail, self.cmd("show", "W"))
        self.assertIn("No final result yet", self.cmd("show", "W"))
        self.cmd("withdraw", "W", "--note", receipt["note"])
        timeline = self.cmd("timeline", "W", "--json")
        self.assertNotIn("partial_check", timeline)
        self.assertNotIn("partial_outcome", timeline)
        self.assertNotIn("Build green", timeline)
        self.assertEqual(state()["status"], "active")
        self.cmd("result", "W", "1", "pass", "Full run passed")
        self.assertEqual(state()["status"], "done")

    def test_partial_result_does_not_clear_wait_or_final_failure(self):
        self.cmd("plan", "W", "Release")
        self.cmd("add", "W", "Check", "--test")
        self.cmd("wait", "W", "1", "Confirm receipt", "--on", "Sam")

        def task():
            return json.loads(self.cmd("show", "W", "--json"))["tasks"][0]

        wait = task()["waits"][0]
        message = self.cmd(
            "result", "W", "1", "fail", "Browser failed, rerun pending", "--partial", tty=True
        )
        self.assertIn("Task unchanged", message)
        self.assertNotIn("Next", message)
        self.assertIn("Partial check failed", self.cmd("timeline", "W"))
        waiting = task()
        self.assertEqual(waiting["status"], "waiting")
        self.assertEqual(waiting["waits"][0]["on"], "Sam")
        self.assertEqual(waiting["waits"][0]["start"], wait["start"])
        self.cmd("result", "W", "1", "fail", "Suite failed")
        self.cmd("result", "W", "1", "pass", "Unit tests only", "--partial")
        self.assertEqual(task()["status"], "failed")
        self.assertEqual(task()["detail"], "Suite failed")
        resume = json.loads(self.cmd("show", "W", "--json"))["resume"]
        self.assertEqual(resume["evidence"]["outcome"], "fail")
        self.assertIn("Partial check passed", resume["partial"])

    def test_partial_result_rejects_invalid_target_without_writing(self):
        self.cmd("plan", "W", "Release")
        self.cmd("add", "W", "Check", "--test")
        self.cmd("add", "W", "Work")
        self.cmd("add", "W", "Completed", "--test")
        self.cmd("result", "W", "3", "pass")
        self.cmd("start", "W", "1")
        before = self.cmd("timeline", "W", "--json")
        for args, error in [
            (["1", "pass"], "Describe the partial"),
            (["1", "fail", "Subset", "--agent", "Elsewhere"], "active under"),
            (["2", "pass", "Subset"], "test task"),
            (["3", "pass", "Subset"], "closed"),
            (["4", "fail", "Subset"], "Unknown task"),
        ]:
            with self.assertRaisesRegex(Error, error):
                self.cmd("result", "W", *args, "--partial")
        self.assertEqual(self.cmd("timeline", "W", "--json"), before)

    def test_defaults_and_repeatable_migration(self):
        self.assertIn("No default", self.cmd("defaults", "Portal"))
        self.assertEqual(
            json.loads(self.cmd("defaults", "Portal", "build", "release", "--json")), ["build", "release"]
        )
        self.cmd("plan", "W", "Draft", "--project", "Portal")
        self.assertIn("Next: build", self.cmd("delivery", "W"))
        self.cmd("defaults", "Portal", "--clear")
        self.cmd("plan", "A", "No stages")
        self.cmd("stages", "A", "QA", "release", "--project-default")
        self.assertIn("QA", self.cmd("defaults", "Personal"))
        store = Store(self.path)
        with closing(store.db):
            before = store.event_batch(0, 50)
            store._upgrade()
            self.assertEqual(store.event_batch(0, 50), before)

    def test_reject_invalid_parameters_before_writing(self):
        for parse, value in (
            (cli.clean, " "),
            (cli.cost, "-1"),
            (cli.cost, "inf"),
            (cli.tokens, "-2"),
            (cli.payload, "{"),
            (cli.payload, "[1]"),
            (cli.payload, '{"a":NaN}'),
            (cli.head, "abc"),
        ):
            with self.subTest(parse=parse, value=value), self.assertRaises(argparse.ArgumentTypeError):
                parse(value)
        self.assertEqual(cli.head("A" * 64), "a" * 64)
        with (
            patch.object(cli, "main", side_effect=KeyboardInterrupt),
            self.assertRaises(SystemExit) as error,
        ):
            cli.entrypoint()
        self.assertEqual(error.exception.code, 130)
        self.assertFalse(self.path.exists())

    def test_bad_files_and_single_team_selection(self):
        path = self.folder / "config.json"
        path.write_text("not json")
        with self.assertRaises(policy.ConfigError):
            policy.profiles(path)
        profile = {"revision": "1", "stages": ["build"]}
        path.write_text(json.dumps({"version": 1, "teams": {"only": profile}}))
        self.assertEqual(policy.select(path, None)["team"], "only")
        with self.assertRaisesRegex(policy.ConfigError, "aliases"):
            policy.load_yaml("one: &id [1]\ntwo: *id")
        with patch.dict(sys.modules, yaml=None), self.assertRaisesRegex(policy.ConfigError, "PyYAML"):
            policy.load_yaml("version: 1")
        path.write_bytes(b"\xff")
        with self.assertRaisesRegex(policy.ConfigError, "UTF-8"):
            self.cmd("milestones", "draft", "Portal", "--from", str(path))


class ProcessTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.store = Store(":memory:", clock=lambda: self.now)
        self.addCleanup(self.store.db.close)
        self.store.write("W", "plan", "Riley", title="Draft")

    def timed(self, spawn):
        with redirect_stderr(io.StringIO()):
            return cli.timed(
                self.store,
                "W",
                "Riley",
                dict(user="Riley", lane="checks", name="verify"),
                ["tool"],
                spawn=spawn,
            )

    def test_long_running_process_sends_heartbeat_and_records_signal(self):
        child = Mock()
        child.wait.side_effect = [
            subprocess.TimeoutExpired("tool", 1),
            subprocess.TimeoutExpired("tool", 1),
            -15,
        ]
        with patch.object(cli.time, "monotonic", side_effect=[0, 1, 301, 302]):
            self.assertEqual(self.timed(lambda args: child), 143)
        events = self.store.read("W").events
        self.assertEqual([e["kind"] for e in events], ["plan", "begin", "pulse", "end"])
        self.assertEqual(events[-1]["outcome"], "failed")

    def test_interruption_cleans_up_child_and_ends_activity(self):
        for exited in (None, 0):
            child = Mock()
            child.wait.side_effect = [KeyboardInterrupt, 0]
            child.poll.return_value = exited
            self.assertEqual(self.timed(Mock(return_value=child)), 130)
            self.assertEqual(child.terminate.called, exited is None)
            self.assertEqual(self.store.read("W").events[-1]["outcome"], "stopped")
        self.assertEqual(self.timed(Mock(side_effect=FileNotFoundError("tool"))), 127)
        self.assertFalse(self.store.read("W").flows["checks"].current)

    def test_termination_before_launch(self):
        spawn = Mock()
        with redirect_stderr(io.StringIO()):
            code = cli.run_timed(
                self.store,
                "W",
                "Riley",
                dict(user="Riley", lane="checks", name="verify"),
                ["tool"],
                spawn,
                lambda: True,
            )
        spawn.assert_not_called()
        self.assertEqual(code, 143)
        self.assertEqual(self.store.read("W").events[-1]["outcome"], "stopped")

    def test_termination_restores_signal_handler_and_bounds_cleanup(self):
        child = Mock()
        child.poll.return_value = None
        child.wait.side_effect = [subprocess.TimeoutExpired("tool", 1), 0]

        def spawn(args):
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
            return child

        with patch.object(cli.signal, "getsignal", return_value=signal.SIG_IGN):
            exited = Mock()
            exited.wait.return_value = 0
            self.assertEqual(self.timed(lambda args: exited), 0)
        previous = signal.getsignal(signal.SIGTERM)
        self.assertEqual(self.timed(spawn), 143)
        child.kill.assert_called_once()
        self.assertEqual(signal.getsignal(signal.SIGTERM), previous)
        self.assertEqual(self.store.read("W").events[-1]["outcome"], "stopped")

    @unittest.skipUnless(os.name == "posix", "Requires catchable SIGTERM")
    def test_terminated_cli_releases_lane(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "reader.db"
            ready = Path(tmp) / "started"
            env = dict(os.environ, DAILIES_DB=str(database), DAILIES_SESSION="", DAILIES_FEATURE="")
            with closing((store := Store(database)).db):
                store.write("W", "plan", "Riley", title="Draft")
            command = [sys.executable, "-m", "dailies", "time", "W", "check", "--", sys.executable, "-c"]
            with subprocess.Popen(
                [
                    *command,
                    "import pathlib,sys,time; pathlib.Path(sys.argv[1]).touch(); time.sleep(20)",
                    str(ready),
                ],
                env=env,
                stderr=subprocess.PIPE,
            ) as proc:
                try:
                    deadline = time.monotonic() + 10
                    while not ready.exists() and proc.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.02)
                    self.assertTrue(ready.exists())
                    proc.terminate()
                    self.assertEqual(proc.wait(timeout=8), 143)
                finally:
                    if proc.poll() is None:
                        proc.kill()
            with closing((store := Store(database, read_only=True)).db):
                event = store.read("W").events[-1]
                self.assertEqual((event["kind"], event["outcome"], event["exit"]), ("end", "stopped", 143))
            subprocess.run([*command, "pass"], env=env, check=True, capture_output=True, timeout=10)

    def test_timeout_retries_identical_page_and_preserves_cursor(self):
        run = Mock(side_effect=[subprocess.TimeoutExpired("hook", 1), subprocess.CompletedProcess([], 0)])
        with self.assertRaisesRegex(Error, "timed out"):
            hooks.dispatch(self.store, ["tool"], name="build", run=run)
        hooks.dispatch(self.store, ["tool"], name="build", run=run)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0], run.call_args_list[1])

    def test_stream_filter_and_idle_wait(self):
        out = io.StringIO()
        with redirect_stdout(out):
            hooks.dispatch(self.store, [], limit=1, kind=["note"])
            self.assertEqual(out.getvalue(), "")
            idle = Mock(side_effect=KeyboardInterrupt)
            with self.assertRaises(KeyboardInterrupt):
                hooks.dispatch(self.store, [], follow=True, limit=1, sleep=idle)
            idle.assert_called_once_with(0.5)
            self.assertEqual(json.loads(out.getvalue())["kind"], "plan")

    def test_empty_page_does_not_spin_or_advance_a_hook(self):
        # A page can disappear between reading the high-water mark and fetching it.
        run = Mock()
        with patch.object(self.store, "event_batch", return_value=[]):
            hooks.dispatch(self.store, ["tool"], name="snapshot", run=run)
        run.assert_not_called()
        run.return_value = subprocess.CompletedProcess([], 0)
        hooks.dispatch(self.store, ["tool"], name="snapshot", run=run)
        self.assertEqual(json.loads(run.call_args.kwargs["input"])["seq"], 1)
