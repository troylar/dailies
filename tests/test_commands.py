"""Labels for assistant shell commands: known steps in simple chains, and nothing guessed."""

import io
import json
import os
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dailies import live_tools, observations
from dailies.storage import Store

HEREDOC = "git commit -m \"$(cat <<'EOF'\nAdd it; gh pr create\nEOF\n)\""
CALLS = {
    "claude": ("Bash", "tool_name", "tool_input", "command"),
    "codex": ("exec_command", "tool_name", "tool_input", "cmd"),
    "copilot": ("bash", "toolName", "toolArgs", "command"),
    "kiro": ("execute_bash", "tool_name", "tool_input", "command"),
    "opencode": ("bash", "tool_name", "tool_input", "command"),
}
LABELS = [
    # Direct commands keep their labels.
    ("pytest -q", "Tests"),
    ("  uv run   pytest", "Tests"),
    (".venv/bin/python -m pytest", "Tests"),
    ("go build ./...", "Build"),
    ("gh pr create", "Pull request"),
    ("pytest -q | tail -5", "Tests"),
    ("pytest $(cat list)", "Tests"),
    ("ls", "Shell"),
    ("", "Shell"),
    # The examples in the issue.
    ("git push && gh pr create", "Pull request"),
    ('git add . && git commit -m "Save drafts"', "Commit"),
    ("cd app && pytest -q", "Tests"),
    ('echo "gh pr create"', "Shell"),
    ("false && gh pr create", "Pull request"),
    # Several known steps get one name.
    ("npm test; npm run build", "Tests"),
    ("pytest && git commit -m x && git push", "Commit"),
    ("gh pr create --fill && pytest", "Pull request"),
    # Plain quoting, options, redirections and line continuations.
    ("git commit -am 'a && b; c'", "Commit"),
    ("git -C app -c user.name=Sam commit", "Commit"),
    ("git --no-pager commit", "Commit"),
    ('git add "$FILE" ${OTHER} $THIRD && git commit -m "costs $5 \\"now\\""', "Commit"),
    ("pytest > log 2>&1 && git commit -m x", "Commit"),
    ("make lint &> log; pytest", "Tests"),
    ("git add . && \\\n  git commit -m x", "Commit"),
    ("git add . &&\n  git commit -m x\n", "Commit"),
    ("find . -name x -exec touch {} \\; && pytest", "Tests"),
    ("sort < names && pytest", "Tests"),
    ("echo a#b && pytest", "Tests"),
    (HEREDOC, "Commit"),
    ("git add . && " + HEREDOC + " && gh pr create", "Commit"),
    # Similar words are not the command.
    ("echo git commit", "Shell"),
    ("git commit-tree x", "Shell"),
    ("git log && gh pr view", "Shell"),
    ("'gh pr create'", "Shell"),
    ("gh pr create$(x)", "Shell"),
    ('pytest"x', "Shell"),
    # Unclear or conditional.
    ("echo 'x && gh pr create", "Shell"),
    ('echo "$(x)" && gh pr create', "Shell"),
    ('echo "`x`" && gh pr create', "Shell"),
    ("echo `x` && gh pr create", "Shell"),
    ("echo ${x:-a} && gh pr create", "Shell"),
    ("echo $'it\\'s && gh pr create'", "Shell"),
    ("(gh pr create)", "Shell"),
    ("$TOOL pr create", "Shell"),
    ("bash -c 'gh pr create'", "Shell"),
    ("ls | cat && gh pr create", "Shell"),
    ("ls || gh pr create", "Shell"),
    ("ls & gh pr create", "Shell"),
    ("ls # && gh pr create", "Shell"),
    ("ls;# x; gh pr create", "Shell"),
    ("cat <<EOF && gh pr create\nEOF", "Shell"),
    ("ls\ngh pr create", "Shell"),
    ("if false; then true; gh pr create; fi", "Shell"),
    ("exit 0; gh pr create", "Shell"),
    ("true && { false; gh pr create; }", "Shell"),
    ("pytest() { true; }", "Shell"),
    ("ls;; pytest", "Shell"),
    ("ls \\", "Shell"),
    # Dailies does not record itself.
    ("dailies show WEB-5", None),
    ("python -m dailies note WEB-5 x && echo ok", None),
    ("dailies show WEB-5 && pytest", "Tests"),
]


class Commands(unittest.TestCase):
    def test_labels_for_every_assistant(self):
        for provider, (tool, name, field, key) in CALLS.items():
            for command, expected in LABELS:
                with self.subTest(provider=provider, command=command):
                    data = {name: tool, field: {key: command}, "tool_use_id": "one"}
                    item = observations.normalize("s", "before", data, provider=provider)
                    self.assertEqual(item and item["name"], expected)

    def test_long_commands(self):
        text = "word " * 5_000
        self.assertEqual(observations.classify(f"git commit -m '{text}' && gh pr create"), "Pull request")
        # The scan has a limit, and a word cut in half is not a match.
        limit = observations.SCAN_LIMIT
        self.assertEqual(observations.classify("true " + "x" * limit + " && pytest"), "Shell")
        start = "true " + "x" * (limit - 15) + "; pytest"
        self.assertEqual(observations.classify(start[: limit - 1] + "-other"), "Shell")
        self.assertEqual(observations.classify("x" * (limit + 1)), "Shell")
        began = time.perf_counter()
        for command in (
            "'" * 3,
            '"' + "a$" * limit,
            "a;" * limit,
            "\\" * limit,
            "a " * limit,
            "\n" * limit,
        ):
            self.assertEqual(observations.classify(command + '"'), "Shell")
        self.assertLess(time.perf_counter() - began, 5)

    def test_moving_first(self):
        for command, expected in (
            ("gh pr create", False),
            ("git push && gh pr create", False),
            ("gh pr create && cd ..", False),
            ("cd ../other && gh pr create", True),
            ("git checkout -b new && gh pr create", True),
            ("git -C app switch new; gh pr create", True),
            ("gh pr checkout 5 && gh pr merge", True),
            ("ls", False),
        ):
            with self.subTest(command=command):
                self.assertEqual(observations.moves_first(command), expected)


class Callbacks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "work.db"
        with closing(Store(self.path).db):
            pass
        self.enterContext(
            patch.dict(os.environ, DAILIES_DB=str(self.path), DAILIES_SESSION="", DAILIES_FEATURE="")
        )
        self.enterContext(
            patch.object(live_tools, "branch_refs", return_value=["https://github.com/example/a/tree/b"])
        )
        self.schedule = self.enterContext(patch.object(live_tools, "schedule_pr"))

    def run_command(self, command, code):
        for phase in ("before", "after"):
            data = dict(
                session_id="s",
                tool_use_id=command,
                tool_name="Bash",
                tool_input={"command": command},
                cwd=".",
            )
            if phase == "after":
                data["exit_code"] = code
            stream = SimpleNamespace(buffer=io.BytesIO(json.dumps(data).encode()))
            with patch("sys.stdin", stream):
                self.assertEqual(observations.receive("claude", phase), 0)
        with closing(Store(self.path, read_only=True).db) as db:
            return db.execute("SELECT name, outcome FROM live_tools ORDER BY revision DESC").fetchone()

    def test_pull_request_status_still_needs_verification(self):
        # A failed chain is shown as failed and claims nothing.
        self.assertEqual(tuple(self.run_command("false && gh pr create", 1)), ("Pull request", "failed"))
        self.schedule.assert_not_called()
        # The recorded branch belongs to the starting folder, so it cannot verify a chain that moves.
        self.assertEqual(
            tuple(self.run_command("cd ../b && gh pr create", 0)), ("Pull request", "finished")
        )
        self.schedule.assert_not_called()
        self.assertEqual(
            tuple(self.run_command("git push && gh pr create", 0)), ("Pull request", "finished")
        )
        self.schedule.assert_called_once()

    def test_command_text_is_not_stored(self):
        self.run_command("git add private-marker && git commit -m private-marker", 0)
        self.assertNotIn(b"private-marker", self.path.read_bytes())


if __name__ == "__main__":
    unittest.main()
