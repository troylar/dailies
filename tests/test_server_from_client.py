"""What a connected computer and a CI job fill in about where an update came from."""

import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

from dailies import connected
from dailies.tracker import Error

try:
    from tests.test_server_macs import URL, Computer
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

ASSISTANTS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID")
OK = (sys.executable, "-c", "pass")


class Filled(Computer):
    linking = ()

    def setUp(self):
        super().setUp()
        clear = {name: "" for name in ASSISTANTS}
        self.enterContext(patch.dict(os.environ, clear))
        self.git("init", "-q", "-b", "invite-link")
        self.git("remote", "add", "origin", "https://user:s3cret@github.com/example/portal.git")
        self.git("commit", "-qm", "x", "--allow-empty")
        self.commit = self.git("rev-parse", "HEAD")
        self.connect()

    def git(self, *args):
        env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        fixed = ("-c", f"core.hooksPath={os.devnull}", "-c", "user.name=a", "-c", "user.email=a@x")
        done = subprocess.run(
            ["git", *fixed, *args], cwd=self.home, env=env, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    def origins(self, kind=""):
        entries = self.work.journal(self.olive, "Portal", limit=200)["entries"]
        return [row["from"] for row in entries if row["from"] and row["kind"].startswith(kind)]

    def sent(self):
        return [body["from"] for _, body, _ in self.seen if body and "from" in body]

    def test_a_command_says_what_git_knows_and_nothing_about_the_computer(self):
        self.run_cli("start", "P-1", "1")
        (origin,) = self.origins("task.started")
        self.assertEqual(
            (origin["repository"], origin["worktree"], origin["branch"], origin["commit"]),
            ("https://github.com/example/portal", self.home.name, "invite-link", self.commit),
        )
        self.assertEqual(
            (origin["tool"], origin["session"], origin["mode"], origin["via"]),
            (None, None, "not said", "command"),
        )
        everything = json.dumps(self.seen)
        self.assertNotIn(str(self.home), everything)
        self.assertNotIn("s3cret", everything)

    def test_an_assistant_is_named_only_when_it_says_so(self):
        for env, tool, session in (
            (dict(CLAUDECODE="1", CLAUDE_CODE_SESSION_ID="c-1"), "claude", "c-1"),
            (dict(CODEX_THREAD_ID="x-2"), "codex", "x-2"),
            (dict(CLAUDECODE="1"), "claude", None),
        ):
            with self.subTest(env), patch.dict(os.environ, env):
                self.run_cli("note", "P-1", "Made up")
                origin = self.sent()[-1]
                self.assertEqual(
                    (origin.get("tool"), origin.get("session"), origin["via"]), (tool, session, "skill")
                )
                self.assertNotIn("mode", origin)

    def test_the_assistant_tools_say_a_skill_sent_it(self):
        self.tool("change_task", issue="P-1", task="1", action="start")
        self.assertEqual(self.origins("task.started")[0]["via"], "skill")

    def test_a_change_that_waited_keeps_where_it_was_made(self):
        self.fault = "down"
        self.run_cli("start", "P-1", "1")
        self.git("checkout", "-q", "-b", "later")
        self.fault = None
        self.run_cli("server", "send")
        self.assertEqual(self.origins("task.started")[0]["branch"], "invite-link")

    def test_the_git_hook_says_so_and_keeps_the_branch_to_itself_without_titles(self):
        self.git("commit", "-qm", "Fix P-1", "--allow-empty")
        commit = self.git("rev-parse", "HEAD")
        self.run_cli("git-hook", "--commit", commit, "--branch", "refs/heads/invite-link")
        origin = self.sent()[-1]
        self.assertEqual((origin["via"], origin["commit"]), ("hook", commit))
        self.assertNotIn("branch", origin)
        self.assertNotIn("invite-link", json.dumps(self.seen))
        self.connect("--commit-titles")
        self.run_cli("git-hook", "--commit", commit, "--branch", "refs/heads/invite-link")
        self.assertEqual(self.sent()[-1]["branch"], "invite-link")

    def test_a_timed_command_and_a_ci_job(self):
        self.run_cli("time", "P-1", "unit tests", "--", *OK)
        self.assertEqual({origin["branch"] for origin in self.origins("test.")}, {"invite-link"})
        with patch.dict(os.environ, {"DAILIES_KEY": self.secret}):
            self.run_cli(
                "server",
                "report",
                "--server",
                URL,
                "--project",
                "Portal",
                "--id",
                "7:1",
                "--result",
                "passed",
            )
        (origin,) = self.origins("ci.")
        self.assertEqual((origin["via"], origin["commit"]), ("command", self.commit))

    def test_a_sign_of_life_sends_nothing_about_where_it_came_from(self):
        asked = []

        class Line:
            def ask(self, method, body):
                asked.append(body)
                return {}

        send = connected.direct(Line(), "Portal")
        send("run_heartbeat", dict(run="r1"))
        send("run_finish", dict(run="r1", result="passed"))
        self.assertEqual(["from" in body for body in asked], [False, True])

    def test_a_named_branch_wins_over_the_one_checked_out(self):
        self.run_cli(
            "server", "report", "--project", "Portal", "--id", "r1", "--branch", "other", "--", *OK
        )
        for origin in self.origins("test."):
            self.assertEqual((origin["branch"], origin["commit"]), ("other", None))
        self.assertEqual(len(self.origins("test.")), 2)

    def test_a_part_that_cannot_be_sent_is_left_out_and_the_change_still_arrives(self):
        with patch.dict(os.environ, dict(CLAUDECODE="1", CLAUDE_CODE_SESSION_ID="x" * 200)):
            self.run_cli("start", "P-1", "1")
        (origin,) = self.origins("task.started")
        self.assertEqual((origin["tool"], origin["session"]), ("claude", None))

    def test_what_the_server_would_refuse_never_leaves(self):
        for name, value in (
            ("worktree", "a/b"),
            ("worktree", ".."),
            ("branch", "/etc"),
            ("branch", "a\\b"),
            ("session", "two\nlines"),
            ("session", ""),
        ):
            with self.subTest(value=value):
                self.assertFalse(connected._sendable(name, value))
        with patch.object(connected.privacy, "screen", side_effect=Error("no")):
            self.assertFalse(connected._sendable("branch", "fine"))
        with patch.object(connected.branch_distance, "read", side_effect=Error("no")):
            self.assertIsNone(connected._git(".", "rev-parse", "HEAD"))

    def test_outside_a_repository_only_the_folder_is_unknown_too(self):
        os.chdir(self.home.parent)
        self.run_cli("start", "P-1", "1")
        self.assertEqual(self.sent()[-1], dict(via="command"))


if __name__ == "__main__":
    unittest.main()
