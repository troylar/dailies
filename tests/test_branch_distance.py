"""Branch comparisons use only cached refs and never switch or modify a checkout."""

import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import branch_distance as distance
from dailies import cli
from dailies.tracker import Error


class BranchDistance(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.repo = self.root / "local"
        self.repo.mkdir()
        self.db = self.root / "absent.db"
        self.enterContext(
            patch.dict(
                os.environ, DAILIES_DB=str(self.db), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull
            )
        )
        self.git("init", "-b", "feature")
        self.git("remote", "add", "origin", "https://example.invalid/private.git")
        self.base = self.commit()
        self.ref = "refs/remotes/origin/trunk"
        self.git("update-ref", self.ref, self.base)
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", self.ref)

    def git(self, *args):
        return subprocess.check_output(
            [
                "git",
                "-C",
                str(self.repo),
                "-c",
                "user.name=Sam",
                "-c",
                "user.email=sam@example.invalid",
                "-c",
                "commit.gpgSign=false",
                *args,
            ],
            text=True,
            stderr=subprocess.PIPE,
        ).strip()

    def commit(self):
        self.git("commit", "--allow-empty", "-m", "test")
        return self.git("rev-parse", "HEAD")

    def run_cli(self, *args, root=None, code=0):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(cli.main(["repo-distance", "--worktree", str(root or self.repo), *args]), code)
        self.assertNotIn("example.invalid", output.getvalue())
        self.assertFalse(self.db.exists())
        return output.getvalue()

    def test_distance(self):
        self.assertIn("0 ahead · 0 behind", self.run_cli())
        one = self.commit()
        self.assertIn("1 ahead · 0 behind", self.run_cli())
        self.git("update-ref", self.ref, one)
        self.git("switch", "-c", "another", self.base)
        self.assertIn("0 ahead · 1 behind", self.run_cli())
        (self.repo / "new").write_text("pending")
        self.git("add", "new")
        self.git("commit", "-m", "different")
        head = self.commit()
        (self.repo / "new").write_text("unsaved")
        index = self.repo / ".git/index"
        before = index.read_bytes()
        with patch.dict(os.environ, GIT_DIR="missing", GIT_WORK_TREE="elsewhere"):
            data = json.loads(self.run_cli("--json"))
        self.assertEqual(data["schema"], "dailies.branch-distance.v1")
        self.assertEqual(
            (data["ahead"], data["behind"], data["target"], data["head"], data["target_commit"]),
            (2, 1, "trunk", head, one),
        )
        self.assertEqual(data["freshness"], "unknown")
        self.assertEqual(data["branch"], "another")
        self.assertIn("2 ahead · 1 behind", self.run_cli())
        self.assertEqual(index.read_bytes(), before)
        self.assertEqual((self.repo / "new").read_text(), "unsaved")
        self.assertFalse((self.repo / ".git/FETCH_HEAD").exists())

    def test_target(self):
        self.git("update-ref", "refs/remotes/team/release/2", self.base)
        self.git("switch", "--detach")
        args = ("--remote", "team", "--target", "release/2")
        self.assertIn("Detached HEAD → team/release/2", self.run_cli(*args))
        data = json.loads(self.run_cli(*args, "--json"))
        self.assertEqual((data["target_source"], data["branch"]), ("explicit", None))
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/team/release/2")
        self.assertIn("No cached default", self.run_cli(code=1))
        self.assertIn("unavailable locally", self.run_cli("--target", "main", code=1))
        for args in (
            ("--target", "trunk~1"),
            ("--target", "refs/heads/main"),
            ("--target", "HEAD"),
            ("--remote", "origin/other"),
            ("--remote", ".."),
        ):
            with self.subTest(args=args), self.assertRaises(Error):
                self.run_cli(*args)
        with self.assertRaises(Error):
            self.run_cli(root=self.root)
        nested = self.repo / "sub"
        nested.mkdir()
        with self.assertRaises(Error):
            self.run_cli(root=nested)

    def test_linked(self):
        linked = self.root / "linked"
        self.git("worktree", "add", "--detach", str(linked), self.base)
        self.assertIn("Detached HEAD", self.run_cli(root=linked))
        self.git("symbolic-ref", "refs/remotes/origin/alias", "refs/heads/feature")
        self.assertIn("unavailable locally", self.run_cli("--target", "alias", code=1))

    def test_exact_inputs(self):
        with self.assertRaises(Error):
            self.run_cli(root=str(self.repo) + " ")
        for opt, value in [("--remote", " origin"), ("--target", "trunk ")]:
            with self.assertRaises(Error):
                self.run_cli(opt, value)
        self.git("tag", "-a", "v1", "-m", "annotated")
        oid = self.git("rev-parse", "refs/tags/v1")
        self.git("update-ref", self.ref, oid)
        data = json.loads(self.run_cli("--json", code=1))
        self.assertEqual(
            (data["reason"], data["target_commit"], data["behind"]), ("missing-target", None, None)
        )
        self.git("symbolic-ref", "HEAD", "refs/tags/v1")
        data = json.loads(self.run_cli("--json", code=1))
        self.assertEqual((data["reason"], data["head"], data["ahead"]), ("missing-head", None, None))

    def test_incomplete(self):
        self.git("switch", "--orphan", "fresh")
        self.assertIn("no readable HEAD", self.run_cli(code=1))
        self.git("commit", "--allow-empty", "-m", "unrelated")
        self.assertIn("No common ancestor", self.run_cli(code=1))
        (self.repo / ".git/shallow").write_text(self.base + "\n")
        data = json.loads(self.run_cli("--json", code=1))
        self.assertEqual(
            (data["status"], data["reason"], data["ahead"], data["behind"]),
            ("unknown", "shallow", None, None),
        )

    def test_unavailable_and_changing(self):
        for error in (OSError(), subprocess.TimeoutExpired("git", 10), UnicodeError()):
            with patch("subprocess.run", side_effect=error), self.assertRaises(Error):
                self.run_cli()
        read = distance.read
        for command, occurrence, override, reason in (
            ("rev-list", 1, None, "incomplete"),
            ("rev-list", 1, "a b", "incomplete"),
            ("show-ref", 4, "b" * 40, "changed"),
            ("show-ref", 3, "a" * 40, "changed"),
            ("symbolic-ref", 4, "refs/heads/switch", "changed"),
            ("rev-parse", 2, None, "incomplete"),
            ("symbolic-ref", 5, "refs/heads/alias", "changed"),
            ("symbolic-ref", 6, None, "changed"),
        ):
            calls = []

            def changed(
                root, *args, command=command, occurrence=occurrence, override=override, calls=calls
            ):
                if args[0] == command:
                    calls.append(args)
                    if len(calls) == occurrence:
                        return override
                return read(root, *args)

            with (
                self.subTest(command=command, occurrence=occurrence),
                patch.object(distance, "read", changed),
            ):
                data = json.loads(self.run_cli("--json", code=1))
                self.assertEqual(data["reason"], reason)
                self.assertIsNone(data["ahead"])
