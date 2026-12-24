import contextlib
import io
import json
import runpy
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from functools import partial
from pathlib import Path
from unittest.mock import patch

from tools import issues


class CommitReferences(unittest.TestCase):
    def test_valid(self):
        for message in ("Fixes #7", "Run tests (troylar/dailies#7)", "Title (#3)\n\nRefs #7"):
            issues.check("new", message, lambda n: n == "7")
        for sha, number in issues.BACKFILL.items():
            issues.check(sha, "old", lambda n, expected=number: n == expected)

    def test_old_merges_name_their_issue(self):
        merges = {
            "436756bcd0249b60a423156831ba6085e9a3bab3": ("Merge pull request #519", "518"),
            "3d0bf57a03343383ff962d4a709d632bf5bf8d6f": ("Merge pull request #586", "584"),
        }
        for sha, (message, number) in merges.items():
            issues.check(sha, message, lambda n, expected=number: n == expected)
            with self.assertRaises(ValueError):
                issues.check("new", message, lambda _: True)

    def test_missing(self):
        for message in ("Unlinked", "PR #3", "Refs another/repo#7", "Refs me/troylar/dailies#7", "#7b"):
            with self.assertRaises(ValueError):
                issues.check("new", message, lambda n: n == "7")

    def test_reference_context_and_lookup_failures(self):
        with self.assertRaises(ValueError):
            issues.check("new", "Handle data row #7", lambda _: True)
        for text in ("Fix data row #404\n\nRefs #7", "Related to #123, #4 and #7", "Resolves: #3, #7"):
            seen = []

            def lookup(number, seen=seen):
                seen.append(number)
                return number == "7"

            issues.check("new", text, lookup)
            self.assertNotIn("404", seen)
        self.addCleanup(issues.is_issue.cache_clear)
        missing = subprocess.CalledProcessError(1, ["gh"], stderr="gh: Not Found (HTTP 404)")
        outage = subprocess.CalledProcessError(1, ["gh"], stderr="HTTP 503")
        with patch(
            "subprocess.check_output",
            side_effect=[
                missing,
                json.dumps(dict(html_url="https://github.com/troylar/dailies/issues/7")),
                outage,
            ],
        ):
            issues.check("new", "Refs #404 and #7")
            with self.assertRaises(subprocess.CalledProcessError):
                issues.check("new", "Refs #503")

    def test_lookup(self):
        with patch(
            "subprocess.check_output",
            side_effect=[
                json.dumps(dict(html_url="https://github.com/troylar/dailies/issues/7")),
                json.dumps(dict(pull_request={}, html_url="https://github.com/troylar/dailies/issues/3")),
            ],
        ) as api:
            self.addCleanup(issues.is_issue.cache_clear)
            self.assertTrue(issues.is_issue("7"))
            self.assertTrue(issues.is_issue("7"))
            self.assertFalse(issues.is_issue("3"))
            self.assertEqual(api.call_count, 2)

    def test_range(self):
        with self.assertRaises(ValueError):
            list(issues.commits("unknown", "b" * 40))
        with patch("subprocess.check_output", side_effect=["a\nb\n", "First #4", "Second #5"]) as git:
            self.assertEqual(list(issues.commits(None, "a" * 40)), [("a", "First #4"), ("b", "Second #5")])
            self.assertEqual(git.call_args_list[0].args[0], ["git", "rev-list", "a" * 40])


class CommitRanges(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            cwd=self.folder,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()

    def commit(self, message):
        self.git("commit", "--allow-empty", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def publish_main(self):
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def shas(self, base, head, main_push=False, pull_request=False):
        stderr = io.StringIO()
        with contextlib.chdir(self.folder), redirect_stderr(stderr):
            found = [sha for sha, _ in issues.commits(base, head, main_push, pull_request)]
        return found, stderr.getvalue()

    def test_force_push_missing_base(self):
        self.commit("Main (Refs #1)")
        self.publish_main()
        head = self.commit("Branch (Refs #583)")
        found, note = self.shas("f" * 40, head)
        self.assertEqual(found, [head])
        self.assertIn("is not an ancestor of the head; checking commits not on origin/main.", note)

    def test_force_push_rewritten_base(self):
        self.commit("Main (Refs #1)")
        self.publish_main()
        self.git("checkout", "-q", "-b", "topic")
        old = self.commit("v1 (Refs #583)")
        self.git("reset", "-q", "--hard", "main")
        first = self.commit("v2 (Refs #583)")
        head = self.commit("v2 again (Refs #583)")
        found, note = self.shas(old, head)
        self.assertEqual(found, [head, first])
        self.assertIn(old, note)

    def test_branch_merged_main_skips_main_commits(self):
        self.commit("Main (Refs #1)")
        self.publish_main()
        self.git("checkout", "-q", "-b", "topic")
        before = self.commit("Branch (Refs #583)")
        self.git("checkout", "-q", "main")
        self.commit("Merge pull request #519 from x/y")
        self.publish_main()
        self.git("checkout", "-q", "topic")
        self.git("merge", "-q", "--no-ff", "-m", "Merge main (Refs #583)", "main")
        after = self.git("rev-parse", "HEAD")
        self.assertEqual(self.shas(before, after), ([after], ""))
        output = io.StringIO()
        with (
            contextlib.chdir(self.folder),
            patch("sys.argv", ["issues", "--base", before, "--head", after]),
            patch.object(issues, "check", partial(issues.check, lookup=lambda number: number == "583")),
            redirect_stdout(output),
        ):
            issues.main()
        self.assertEqual(output.getvalue(), f"{after} linked\n")

    def test_push_to_main_keeps_base_range(self):
        base = self.commit("Main (Refs #1)")
        head = self.commit("Merge pull request #519 from x/y")
        self.publish_main()
        self.assertEqual(self.shas(base, head, True), ([head], ""))
        self.assertEqual(self.shas(base, head), ([], ""))

    def test_topic_fast_forward_onto_main_checks_nothing(self):
        base = self.commit("Old main (Refs #1)")
        self.git("branch", "topic")
        head = self.commit("Merge pull request #586 from x/y")
        self.publish_main()
        self.assertEqual(self.shas(base, head), ([], ""))
        self.assertEqual(self.shas(base, head, True), ([head], ""))
        with (
            contextlib.chdir(self.folder),
            patch("sys.argv", ["issues", "--main-push", "--base", base, "--head", head]),
            patch.object(issues, "check", partial(issues.check, lookup=lambda number: number == "583")),
            self.assertRaisesRegex(SystemExit, "could not confirm"),
        ):
            issues.main()
        with (
            contextlib.chdir(self.folder),
            patch("sys.argv", ["issues", "--base", base, "--head", head]),
            redirect_stdout(io.StringIO()) as output,
        ):
            issues.main()
        self.assertEqual(output.getvalue(), "")

    def test_main_push_with_unusable_base_is_reported(self):
        self.commit("Main (Refs #1)")
        head = self.commit("Next (Refs #1)")
        self.publish_main()
        with self.assertRaisesRegex(ValueError, "previous main tip"):
            self.shas("f" * 40, head, True)
        stderr = io.StringIO()
        with (
            contextlib.chdir(self.folder),
            patch("sys.argv", ["issues", "--main-push", "--base", "f" * 40, "--head", head]),
            redirect_stderr(stderr),
            self.assertRaisesRegex(SystemExit, "previous main tip"),
        ):
            issues.main()
        self.assertEqual(stderr.getvalue(), "")

    def test_pull_request_keeps_diverged_parent_as_exclusion(self):
        self.commit("Main (Refs #1)")
        self.publish_main()
        self.git("checkout", "-q", "-b", "parent")
        self.commit("Shared parent work (Refs #480)")
        self.git("checkout", "-q", "-b", "child")
        self.git("checkout", "-q", "parent")
        parent_tip = self.commit("Parent advances (Refs #480)")
        self.git("checkout", "-q", "child")
        head = self.commit("Child work (Refs #583)")
        self.assertEqual(self.shas(parent_tip, head, pull_request=True), ([head], ""))
        shared, note = self.shas(parent_tip, head)
        self.assertEqual(len(shared), 2)
        self.assertIn("not an ancestor", note)
        stderr = io.StringIO()
        output = io.StringIO()
        with (
            contextlib.chdir(self.folder),
            patch("sys.argv", ["issues", "--pull-request", "--base", parent_tip, "--head", head]),
            patch.object(issues, "check", partial(issues.check, lookup=lambda number: number == "583")),
            redirect_stdout(output),
            redirect_stderr(stderr),
        ):
            issues.main()
        self.assertEqual(output.getvalue(), f"{head} linked\n")
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(self.shas(parent_tip, head, pull_request=True)[0], [head])
        self.assertEqual(len(self.shas("0" * 40, head, pull_request=True)[0]), 2)

    def test_topic_push_reports_fallback_once(self):
        self.commit("Main (Refs #1)")
        self.publish_main()
        head = self.commit("Branch (Refs #583)")
        stderr = io.StringIO()
        output = io.StringIO()
        with (
            contextlib.chdir(self.folder),
            patch("sys.argv", ["issues", "--base", "f" * 40, "--head", head]),
            patch.object(issues, "check", partial(issues.check, lookup=lambda number: number == "583")),
            redirect_stdout(output),
            redirect_stderr(stderr),
        ):
            issues.main()
        self.assertEqual(output.getvalue(), f"{head} linked\n")
        self.assertEqual(stderr.getvalue().count("checking commits not on origin/main"), 1)

    def test_missing_main_ref(self):
        base = self.commit("Main (Refs #1)")
        head = self.commit("Branch (Refs #583)")
        self.assertEqual(self.shas(base, head), ([head], ""))
        with self.assertRaisesRegex(ValueError, "git fetch origin main"):
            self.shas("f" * 40, head)
        with self.assertRaisesRegex(ValueError, "git fetch origin main"):
            self.shas("0" * 40, head)
        with (
            contextlib.chdir(self.folder),
            patch("sys.argv", ["issues", "--base", "f" * 40, "--head", head]),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(SystemExit, "Could not select commits"),
        ):
            issues.main()

    def test_branch_creation(self):
        self.commit("Main (Refs #1)")
        self.publish_main()
        self.git("checkout", "-q", "-b", "topic")
        first = self.commit("One (Refs #583)")
        head = self.commit("Two (Refs #583)")
        self.assertEqual(self.shas("0" * 40, head), ([head, first], ""))

    def test_command_checks_each_commit_and_reports_failed_lookup(self):
        self.addCleanup(issues.is_issue.cache_clear)
        head = "b" * 40
        with (
            patch("sys.argv", ["issues", "--head", head]),
            patch(
                "subprocess.check_output",
                side_effect=[
                    "first\nsecond\n",
                    "Refs #7",
                    json.dumps(dict(html_url="https://github.com/troylar/dailies/issues/7")),
                    "Refs #8",
                    subprocess.TimeoutExpired(["gh"], 30),
                ],
            ) as commands,
            redirect_stdout(io.StringIO()) as output,
            self.assertRaisesRegex(SystemExit, "second: could not confirm"),
        ):
            issues.main()
        self.assertEqual(commands.call_args_list[0].args[0], ["git", "rev-list", head])
        self.assertEqual(output.getvalue(), "first linked\n")

    def test_message_file_and_missing_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "message"
            path.write_text("Refs #7", encoding="utf-8")
            with (
                patch("sys.argv", ["issues", "--message", str(path)]),
                patch(
                    "subprocess.check_output",
                    return_value=json.dumps(dict(html_url="https://github.com/troylar/dailies/issues/7")),
                ),
                redirect_stdout(io.StringIO()) as output,
            ):
                runpy.run_path(issues.__file__, run_name="__main__")
            self.assertEqual(output.getvalue(), "commit linked\n")
            path.write_text("No issue", encoding="utf-8")
            with (
                patch("sys.argv", ["issues", "--message", str(path)]),
                self.assertRaisesRegex(SystemExit, "real Dailies issue"),
            ):
                runpy.run_path(issues.__file__, run_name="__main__")
        with (
            patch("sys.argv", ["issues"]),
            redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as error,
        ):
            issues.main()
        self.assertEqual(error.exception.code, 2)
