"""The Git hook in real repositories: right issue, no guesses, no effect on the commit."""

import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, git_hook, live_tools
from dailies.storage import Store
from dailies.tracker import Error

SSH, HTTPS = "git@github.com:example/portal.git", "https://github.com/example/portal"


class GitHook(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.path = self.root / "work.db"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        # Git runs the installed command by name, as it would outside the tests.
        launcher = self.bin / "dailies"
        launcher.write_text(
            f"#!/bin/sh\nPYTHONPATH={shlex.quote(str(Path(__file__).parents[1]))} "
            f'exec {shlex.quote(sys.executable)} -m dailies "$@"\n'
        )
        launcher.chmod(0o755)
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=temp.name,
                PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                DAILIES_DB=str(self.path),
                DAILIES_USER="Sam",
                DAILIES_FEATURE="",
                DAILIES_SESSION="",
                GIT_CONFIG_NOSYSTEM="1",
            )
        )
        (self.root / ".gitconfig").write_text(
            "[user]\nname = Sam\nemail = sam@example.com\n[init]\ndefaultBranch = main\n"
        )
        self.addCleanup(os.chdir, os.getcwd())
        for key, project in (("WEB-5", "Portal"), ("WEB-6", "Portal"), ("BILL-1", "Billing")):
            self.command("plan", key, "Example work", "--project", project)
        self.command("project", "repo", "Portal", "--add", "--remote", HTTPS)
        self.repo = self.checkout("my repo", SSH)
        os.chdir(self.repo)

    def command(self, *args):
        # The command drops Git's own variables, so restore the environment afterwards.
        with patch.dict(os.environ), redirect_stdout(io.StringIO()) as output:
            cli.main(args)
        return output.getvalue()

    def data(self, *args):
        return json.loads(self.command(*args, "--json"))

    def git(self, *args, cwd=None, **env):
        return subprocess.run(
            ["git", *args],
            cwd=cwd or self.repo,
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, **env},
        )

    def checkout(self, name, url):
        directory = self.root / name
        self.git("init", "-q", str(directory), cwd=self.root)
        self.git("remote", "add", "origin", url, cwd=directory)
        return directory

    def commit(self, message, *args, cwd=None):
        result = self.git("commit", "-q", "--allow-empty", "-m", message, *args, cwd=cwd)
        self.assertEqual((result.stdout, result.stderr), ("", ""))
        return self.git("rev-parse", "HEAD", cwd=cwd).stdout.strip()

    def commits(self, key):
        return [row["commit"] for row in self.data("show", key)["commits"]]

    def unmatched(self):
        return [row["commit"] for row in self.data("git-hook", "--status")["unmatched"]]

    def wait(self, read, expected):
        """The hook works in the background."""
        deadline = time.monotonic() + 20
        while (value := read()) != expected and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(value, expected)

    def link(self, key, branch, remote=HTTPS):
        self.command("link", key, f"{remote}/tree/{branch}", "--kind", "branch")

    def record(self, rev="HEAD", *args):
        [row] = self.data("git-hook", "--commit", rev, *args)
        return row

    def test_real_commits_reach_their_issue(self):
        self.assertIn("not installed", self.command("git-hook"))
        self.assertIn("Git hook installed", self.command("git-hook", "--install"))
        self.assertIn("already installed", self.command("git-hook", "--install"))
        self.assertIn("Git hook installed · github.com/example/portal · Portal", self.command("git-hook"))
        self.link("WEB-5", "drafts")
        self.git("checkout", "-q", "-b", "drafts")
        first = self.commit("Save drafts")
        self.wait(lambda: self.commits("WEB-5"), [first])
        named = self.commit("WEB-6: share drafts")
        self.wait(lambda: self.commits("WEB-6"), [named])
        event = self.data("timeline", "WEB-6")["events"][-1]
        self.assertEqual(event["payload"]["data"]["subject"], "WEB-6: share drafts")
        # Amending gives the commit a new hash, counted once.
        amended = self.commit("WEB-6: share all drafts", "--amend")
        self.wait(lambda: self.commits("WEB-6"), [amended])
        # A linked worktree and an HTTPS clone reach the same project.
        tree = self.root / "work tree"
        self.git("worktree", "add", "-q", "-b", "other", str(tree))
        second = self.commit("WEB-6: from a worktree", cwd=tree)
        self.wait(lambda: self.commits("WEB-6")[:1], [second])
        # Rebase onto new work. Both commits keep their issue and count once.
        self.git("checkout", "-q", "--orphan", "base")
        base = self.commit("Start again")
        self.wait(self.unmatched, [base])
        self.git("checkout", "-q", "drafts")
        self.git("rebase", "-q", "--root", "--keep-empty", "--onto", "base")
        moved = self.git("rev-list", "drafts", "--not", "base").stdout.split()
        self.assertNotIn(amended, moved)
        self.wait(lambda: set(self.commits("WEB-6")), {moved[0], second})
        self.wait(lambda: self.commits("WEB-5"), [moved[1]])
        self.assertEqual(self.unmatched(), [base])

    def test_commit_succeeds_without_dailies(self):
        with patch("shutil.which", return_value=None):
            self.command("git-hook", "--install")
        (self.bin / "dailies").unlink()
        self.commit("WEB-5: no tracker here")
        # A failing or missing store does not matter either.
        (self.bin / "dailies").write_text("#!/bin/sh\nexit 3\n")
        (self.bin / "dailies").chmod(0o755)
        self.commit("WEB-5: broken tracker")

    def test_existing_hook_still_runs_and_is_restored(self):
        hooks = self.repo / ".git" / "hooks"
        originals = {
            "post-commit": b"#!/bin/sh\necho ran >> log\nexit 0",
            "post-rewrite": b"#!/usr/bin/env bash\ncat > rewritten\n",
        }
        for name, body in originals.items():
            (hooks / name).write_bytes(body)
            (hooks / name).chmod(0o700)
        self.command("git-hook", "--install")
        self.assertEqual((hooks / "post-commit").stat().st_mode & 0o777, 0o700)
        old = self.commit("WEB-5: first")
        self.wait(lambda: self.commits("WEB-5"), [old])
        new = self.commit("WEB-5: second", "--amend")
        self.assertEqual((self.repo / "log").read_text(), "ran\nran\n")
        self.assertEqual((self.repo / "rewritten").read_text(), f"{old} {new}\n")
        self.wait(lambda: self.commits("WEB-5"), [new])
        self.assertIn("Git hook removed", self.command("git-hook", "--remove"))
        self.assertIn("not installed", self.command("git-hook", "--remove"))
        for name, body in originals.items():
            self.assertEqual((hooks / name).read_bytes(), body)

    def test_install_updates_an_older_block_and_keeps_later_additions(self):
        hooks = self.repo / ".git" / "hooks"
        with patch("shutil.which", return_value="/old/dailies"):
            self.command("git-hook", "--install")
        path = hooks / "post-commit"
        path.write_bytes(path.read_bytes() + b"echo mine\n")
        self.assertIn("Git hook installed", self.command("git-hook", "--install"))
        self.assertNotIn(b"/old/dailies", path.read_bytes())
        self.assertEqual(path.read_bytes().count(git_hook.START.encode()), 1)
        (hooks / "post-rewrite").unlink()
        output = self.command("git-hook")
        self.assertIn("incomplete", output)
        self.assertNotIn("Unmatched", output)
        self.command("git-hook", "--install")
        self.command("git-hook", "--remove")
        self.assertEqual(path.read_bytes(), b"#!/bin/sh\necho mine\n")
        self.assertFalse((hooks / "post-rewrite").exists())

    def test_hooks_that_cannot_be_extended_are_left_alone(self):
        path = self.repo / ".git" / "hooks" / "post-rewrite"
        for body, mode, message in (
            (b"#!/usr/bin/env python3\nprint()\n", 0o755, "not a shell script"),
            (b"#!/bin/sh", 0o755, "not a shell script"),
            (b"#!/bin/sh\n", 0o644, "not executable"),
        ):
            path.write_bytes(body)
            path.chmod(mode)
            # Root can execute anything only when an execute bit is set, so this holds in containers.
            with self.subTest(message=message), self.assertRaisesRegex(Error, message):
                self.command("git-hook", "--install")
            self.assertEqual(path.read_bytes(), body)
            self.assertFalse(path.with_name("post-commit").exists())
        path.unlink()
        path.symlink_to(self.root / "shared")
        with self.assertRaisesRegex(Error, "is a link"):
            self.command("git-hook", "--install")
        block = self.command("git-hook", "--print", "post-rewrite")
        self.assertTrue(block.startswith(git_hook.START) and block.endswith(git_hook.END + "\n"))

    def test_custom_hook_folder(self):
        self.git("config", "core.hooksPath", "team hooks")
        output = self.command("git-hook", "--install")
        self.assertIn("custom hook folder", output)
        self.assertTrue((self.repo / "team hooks" / "post-commit").is_file())
        self.assertFalse((self.repo / ".git" / "hooks" / "post-commit").exists())
        self.assertTrue(self.data("git-hook", "--install")["custom_folder"])
        sha = self.commit("WEB-5: shared folder")
        self.wait(lambda: self.commits("WEB-5"), [sha])

    def test_install_needs_a_linked_repository(self):
        os.chdir(self.checkout("other", "https://github.com/example/other"))
        self.assertIn("not linked to a project", self.command("git-hook"))
        with self.assertRaisesRegex(Error, "not linked to a project"):
            self.command("git-hook", "--install")
        self.commit("WEB-5: elsewhere", cwd=Path.cwd())
        with self.assertRaisesRegex(Error, "not linked to a project"):
            self.command("git-hook", "--commit", "HEAD")
        self.assertEqual(self.commits("WEB-5"), [])

    def test_missing_store_is_not_created(self):
        self.commit("WEB-5: early")
        missing = self.root / "none.db"
        with patch.dict(os.environ, DAILIES_DB=str(missing)):
            self.assertIsNone(self.data("git-hook")["project"])
            with self.assertRaisesRegex(Error, "No local store"):
                self.command("git-hook", "--commit", "HEAD")
        self.assertFalse(missing.exists())

    def test_matching(self):
        self.link("WEB-5", "drafts")
        self.link("WEB-6", "shared")
        self.command("link", "WEB-5", f"{HTTPS}/tree/both", "--kind", "branch")
        self.command("link", "BILL-1", f"{HTTPS}/tree/billing", "--kind", "branch")
        for branch, message, key, reason in (
            ("drafts", "Save drafts", "WEB-5", None),
            ("drafts", "Encode as UTF-8 for WEB-99", "WEB-5", None),
            ("drafts", "WEB-6: share", "WEB-6", None),
            ("drafts", "WEB-6: share\n\nFollows WEB-5.", "WEB-6", None),
            ("main", "Share\n\nCloses WEB-6.", "WEB-6", None),
            ("main", "web-5 is lowercase", None, "No issue key"),
            ("main", "BILL-1: another project", None, "No issue key"),
            ("drafts", "WEB-5 and WEB-6", None, "several issues: WEB-5, WEB-6"),
            ("billing", "Send it", None, "linked to BILL-1 in Billing"),
        ):
            with self.subTest(branch=branch, message=message):
                self.git("checkout", "-q", "-B", branch)
                self.commit(message)
                row = self.record()
                self.assertEqual(row["issue"], key)
                if reason:
                    self.assertEqual(row["result"], "unmatched")
                    self.assertIn(reason, row["reason"])
        with patch.object(live_tools, "resolve_link", return_value=(None, "multiple")):
            self.commit("Anything")
            self.assertIn("linked to several issues", self.record()["reason"])

    def test_unmatched_commit_can_be_recorded_later(self):
        self.git("checkout", "-q", "-b", "drafts")
        sha = self.commit("Save drafts")
        self.assertIn("Unmatched · Portal · No issue key", self.command("git-hook", "--commit", "HEAD"))
        self.record()
        output = self.command("git-hook")
        self.assertIn("Unmatched commits · 1", output)
        self.assertIn(f"{sha[:7]} · Save drafts", output)
        self.link("WEB-5", "drafts")
        self.assertIn("Recorded · Portal · WEB-5", self.command("git-hook", "--commit", sha[:10]))
        self.assertEqual(self.record()["result"], "already recorded")
        self.assertEqual((self.unmatched(), self.commits("WEB-5")), ([], [sha]))

    def rewrite(self, *pairs):
        text = "".join(f"{old} {new}\n" for old, new in pairs)
        with patch("sys.stdin", io.StringIO(text)):
            return self.data("git-hook", "--rewritten")

    def test_rewritten_in_any_order(self):
        with patch.dict(os.environ, GIT_COMMITTER_DATE="2020-01-02T03:04:05Z"):
            first, second = self.commit("First"), self.commit("Second")
        # Neither commit was seen before, so a rebase of old history adds nothing.
        self.assertEqual(self.rewrite((first, second), ("bad", "line"), (first, first)), [])
        # An unmatched commit moves to its new hash.
        self.record(first)
        self.rewrite((first, second))
        self.assertEqual(self.unmatched(), [second])
        # The new commit keeps the earlier issue even if its message and branch no longer say so.
        third = self.commit("WEB-5: third")
        self.record(third)
        fourth = self.commit("Fourth")
        self.record(fourth)
        [row] = self.rewrite((third, fourth))
        self.assertEqual((row["result"], row["issue"]), ("recorded", "WEB-5"))
        self.assertEqual((self.commits("WEB-5"), self.unmatched()), ([fourth], [second]))
        # The replacement was reported before the original commit.
        fifth, sixth = self.commit("WEB-6: fifth"), self.commit("WEB-6: sixth")
        self.record(sixth)
        self.rewrite((fifth, sixth))
        self.record(fifth)
        self.assertEqual(self.commits("WEB-6"), [sixth])

    def test_replacement_reported_before_either_commit(self):
        """The hook starts each report in its own process, so an immediate amend can arrive first."""
        for original, amended, expected in (
            ("WEB-5: save", "WEB-5: save drafts", ("WEB-5", "WEB-5")),
            ("WEB-5: save", "WEB-6: save", ("WEB-5", "WEB-6")),
            ("WEB-5: save", "Save", ("WEB-5", "WEB-5")),
            ("Save", "WEB-5: save", (None, "WEB-5")),
            ("Save", "Save drafts", (None, None)),
        ):
            for late in ("original", "amended"):
                with self.subTest(original=original, amended=amended, last=late):
                    old = self.commit(original)
                    new = self.commit(amended, "--amend")
                    counts = {key: len(self.commits(key)) for key in ("WEB-5", "WEB-6")}
                    self.assertEqual(self.rewrite((old, new)), [])
                    self.assertNotIn(old, self.unmatched())
                    self.assertNotIn(new, self.unmatched())
                    for sha in (new, old) if late == "original" else (old, new):
                        self.record(sha)
                    for key in ("WEB-5", "WEB-6"):
                        self.assertNotIn(old, self.commits(key))
                        self.assertEqual(len(self.commits(key)), counts[key] + (key == expected[1]))
                    self.assertNotIn(old, self.unmatched())
                    self.assertEqual(new in self.unmatched(), expected[1] is None)

    def test_two_amends_reported_backwards(self):
        first = self.commit("WEB-5: one")
        second = self.commit("WEB-5: two", "--amend")
        third = self.commit("WEB-5: three", "--amend")
        self.rewrite((second, third))
        self.rewrite((first, second))
        for sha in (third, second, first):
            self.record(sha)
        self.assertEqual(self.commits("WEB-5"), [third])
        # Undoing an amend within one second gives the first hash again. The reports must not loop.
        back, forth = self.commit("Back"), self.commit("Forth")
        self.rewrite((back, forth))
        self.rewrite((forth, back))
        self.record(forth)
        self.assertLessEqual(len(self.unmatched()), 1)

    def test_commit_details(self):
        self.git(
            "commit",
            "-q",
            "--allow-empty",
            "--allow-empty-message",
            "-m",
            "",
            "--date=2020-01-02T03:04:05Z",
        )
        self.record("HEAD", "--branch", "")
        [row] = self.data("git-hook")["unmatched"]
        self.assertEqual(
            (row["subject"], row["branch"], row["happened_at"]), (None, None, "2020-01-02T03:04:05Z")
        )
        self.commit("WEB-5: password = hunter22", "--date=2099-01-01T00:00:00Z")
        self.assertEqual(self.record()["result"], "recorded")
        [row] = self.data("show", "WEB-5")["commits"]
        self.assertIsNone(row["subject"])
        self.assertLess(row["happened_at"], "2099")
        self.assertNotIn(b"hunter22", self.path.read_bytes())
        self.commit("WEB-6: " + "long " * 100)
        self.record()
        self.assertLessEqual(len(self.data("show", "WEB-6")["commits"][0]["subject"]), 300)
        self.git("checkout", "-q", "--detach")
        self.commit("WEB-6: detached")
        self.record()
        self.assertIsNone(self.data("show", "WEB-6")["commits"][0]["branch"])
        self.git("commit", "-q", "--allow-empty", "-m", "Tidy")
        self.record()
        self.assertIn("Tidy", self.command("git-hook"))

    def test_invalid_use(self):
        with self.assertRaisesRegex(Error, "Unknown commit"):
            self.command("git-hook", "--commit", "missing")
        with self.assertRaisesRegex(Error, "Use --branch with --commit"):
            self.command("git-hook", "--branch", "main")
        with patch.object(git_hook.branch_distance, "read", return_value=None), self.assertRaises(Error):
            git_hook.describe(".", "a" * 40, "", "github.com/example/portal", "Sam", 0)

    def test_failed_write_leaves_the_hook_alone(self):
        with (
            patch("os.replace", side_effect=PermissionError),
            self.assertRaisesRegex(Error, "Cannot change the hooks"),
        ):
            self.command("git-hook", "--install")
        self.assertEqual([p.name for p in (self.repo / ".git" / "hooks").glob("*dailies*")], [])

    def test_assistant_activity_and_hook_record_one_commit(self):
        self.link("WEB-5", "drafts")
        self.git("checkout", "-q", "-b", "drafts")
        store = Store(self.path)
        with closing(store.db):
            item = dict(key="k", token="t", name="Shell", outcome="running", anonymous=False)
            live_tools.record(store.db, item, str(self.repo), "scope", "Codex", store.clock())
        sha = self.commit("Save drafts")
        self.record()
        self.assertEqual(self.commits("WEB-5"), [sha])
        self.assertEqual(len(self.data("activity", "WEB-5")["live"]), 1)

    def test_status_never_writes(self):
        self.commit("WEB-5: one")
        self.record()
        before = self.path.read_bytes()
        self.command("git-hook", "--status")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIsNotNone(shutil.which("dailies"))
