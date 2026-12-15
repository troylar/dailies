"""Check the GitHub adapter's local boundary and provider response handling."""

import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli
from dailies import github_evidence as github
from dailies.storage import Store
from dailies.tracker import Error

NOW = 1765000000
HEAD, BASE = "a" * 40, "b" * 40


def pull():
    return {
        "number": 7,
        "head": {"repo": "fork/portal", "branch": "fix/email", "commit": HEAD},
        "target": {"repo": "owner/portal", "branch": "release/2.1", "commit": BASE},
    }


class GitHubEvidenceTests(unittest.TestCase):
    def test_immutable_revisions_fork_and_check_scope(self):
        replies = iter(
            [
                pull(),
                {"base": BASE, "ahead": 3, "behind": 2},
                {
                    "total_count": 4,
                    "checks": [
                        {"name": "test", "head": HEAD, "status": "completed", "conclusion": "failure"},
                        {"name": "lint", "head": HEAD, "status": "completed", "conclusion": "success"},
                        {"name": "smoke", "head": HEAD, "status": "in_progress"},
                        {"name": "old", "head": BASE, "status": "completed", "conclusion": "success"},
                    ],
                },
            ]
        )
        paths = []

        def request(endpoint, fields):
            paths.append(endpoint)
            return next(replies)

        receipt = github.refresh("Owner/Portal#7", NOW, request)
        self.assertEqual(receipt["head"]["repository"], "github.com/fork/portal")
        self.assertEqual(receipt["target"]["branch"], "release/2.1")
        self.assertEqual(receipt["comparison"]["behind"], 2)
        self.assertEqual([c["state"] for c in receipt["checks"]], ["failed", "passed", "pending"])
        self.assertNotIn("review", receipt)
        self.assertEqual(
            paths,
            [
                "repos/owner/portal/pulls/7",
                f"repos/owner/portal/compare/{BASE}...{HEAD}?per_page=1",
                f"repos/owner/portal/commits/{HEAD}/check-runs?filter=latest&per_page=32",
            ],
        )

    def test_partial_and_unavailable_fields_are_not_inferred(self):
        with self.assertRaisesRegex(Error, "OWNER/REPOSITORY"):
            github.refresh("-m/owner/repo#7", NOW)
        with self.assertRaisesRegex(Error, "identity"):
            github.refresh("owner/portal#3000000000", NOW)
        for invalid in (
            None,
            dict(pull(), number=8),
            dict(pull(), head={"repo": None}),
            dict(pull(), head={"repo": "fork/portal", "branch": "x", "commit": "invalid"}),
            dict(pull(), target=dict(pull()["target"], repo="someone/wrong")),
        ):
            with self.subTest(invalid=invalid):
                receipt = github.refresh("owner/portal#7", NOW, lambda *_, invalid=invalid: invalid)
                self.assertEqual(receipt["availability"], "partial")
                self.assertNotIn("head", receipt)
        for comparison in (
            None,
            {"base": HEAD, "ahead": 1, "behind": 0},
            {"base": BASE, "ahead": -1, "behind": 0},
        ):
            with self.subTest(comparison=comparison):
                replies = iter([pull(), comparison, {"total_count": 2, "checks": []}])
                receipt = github.refresh("owner/portal#7", NOW, lambda *_, replies=replies: next(replies))
                self.assertNotIn("comparison", receipt)
                self.assertEqual(receipt["checks"], [])

    def test_github_pr_state_with_explicit_merge_evidence(self):
        for fields, expected in (
            ({"state": "open", "draft": True}, "draft"),
            ({"state": "open", "draft": False}, "open"),
            ({"state": "closed", "merged": True}, "merged"),
            ({"state": "closed", "merged": False}, "closed"),
            ({"state": "closed"}, None),
        ):
            replies = iter([dict(pull(), **fields), None, None])
            receipt = github.refresh("owner/portal#7", NOW, lambda *_, replies=replies: next(replies))
            self.assertEqual(receipt.get("pr_state"), expected)

    def test_check_state_and_ambiguous_names(self):
        self.assertEqual(github.check_state("completed", "skipped"), "skipped")
        self.assertIsNone(github.check_state("other", None))
        self.assertIsNone(github.check_state("completed", "unrecognized"))
        self.assertEqual(github.check_runs(None, HEAD), [])
        rows = [
            {"name": "duplicate", "head": HEAD, "status": "completed", "conclusion": "success"},
            {"name": "duplicate", "head": HEAD, "status": "completed", "conclusion": "failure"},
            {"name": "ambiguous", "head": HEAD, "status": "completed", "conclusion": "unknown"},
            None,
        ]
        self.assertEqual(github.check_runs({"total_count": len(rows), "checks": rows}, HEAD), [])

        for bad in rows[2:]:
            self.assertEqual(github.check_runs({"total_count": 2, "checks": [rows[0], bad]}, HEAD), [])

    def test_github_cli_only_reads_and_drops_diagnostics(self):
        response = subprocess.CompletedProcess([], 0, b'{"number":7}', b"")
        with patch("dailies.github_evidence.subprocess.run", return_value=response) as run:
            self.assertEqual(github.get("repos/owner/portal/pulls/7", "{number}"), {"number": 7})
            command = run.call_args.args[0]
            self.assertIn("--hostname", command)
            self.assertIn("GET", command)
            self.assertEqual(run.call_args.kwargs["env"]["GH_PROMPT_DISABLED"], "1")
        for code, raw in ((2, b"{}"), (0, b"broken"), (0, b"[]")):
            with patch(
                "dailies.github_evidence.subprocess.run",
                return_value=subprocess.CompletedProcess([], code, raw),
            ):
                self.assertIsNone(github.get("fixed", "{number}"))
        with patch(
            "dailies.github_evidence.subprocess.run", side_effect=subprocess.TimeoutExpired("gh", 10)
        ):
            self.assertIsNone(github.get("fixed", "{number}"))
        with patch("dailies.github_evidence.subprocess.run", side_effect=FileNotFoundError):
            with self.assertRaisesRegex(Error, "GitHub CLI"):
                github.get("fixed", "{number}")

    def test_cli_imports_local_observation_only(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "db"
            with patch.dict(os.environ, {"DAILIES_DB": str(path)}):
                with redirect_stdout(io.StringIO()):
                    cli.main(["plan", "A", "Reset"])
                with patch("dailies.github_evidence.get", side_effect=[pull(), None, None]):
                    with redirect_stdout(io.StringIO()) as output:
                        cli.main(["repo", "A", "--github", "owner/portal#7", "--json"])
                result = json.loads(output.getvalue())["observations"][0]
                self.assertEqual(result["last_seen"]["target"]["branch"], "release/2.1")
                store = Store(path, read_only=True)
                try:
                    self.assertEqual(store.read("A").prs, {})
                    self.assertFalse(store.read("A").delivery.finished)
                finally:
                    store.db.close()
