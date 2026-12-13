import json
import subprocess
import unittest
from unittest.mock import patch

from tools import issues


class CommitReferences(unittest.TestCase):
    def test_valid(self):
        for message in ("Fixes #7", "Run tests (troylar/dailies#7)", "Title (#3)\n\nRefs #7"):
            issues.check("new", message, lambda n: n == "7")
        for sha, number in issues.BACKFILL.items():
            issues.check(sha, "old", lambda n, expected=number: n == expected)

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
            self.assertEqual(
                list(issues.commits("0" * 40, "a" * 40)), [("a", "First #4"), ("b", "Second #5")]
            )
            self.assertIn("refs/remotes/origin/main..", git.call_args_list[0].args[0][2])
