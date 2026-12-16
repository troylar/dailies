"""The discovery command reads one bounded page without a local issue or store."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from dailies import cli, open_pulls
from dailies.tracker import Error
from tests import test_bitbucket_dc_evidence as dc
from tests import test_github_evidence as github


class OpenPulls(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.database = root / "absent.db"
        self.enterContext(patch.dict(os.environ, DAILIES_DB=str(self.database), **dc.ENV))
        self.github = self.enterContext(patch("dailies.github_evidence.get"))
        self.dc = self.enterContext(patch("dailies.bitbucket_dc_evidence.DataCenter.get"))
        self.output = io.StringIO()

    def tearDown(self):
        self.assertFalse(self.database.exists())

    def read(self, *args):
        self.output = io.StringIO()
        with redirect_stdout(self.output):
            self.assertEqual(cli.main(["repo-open", *args]), 0)
        return self.output.getvalue()

    def test_page(self):
        self.github.return_value = {
            "items": [
                dict(github.pull(), number=n, state="open", draft=n == 1, body="private")
                for n in range(1, 26)
            ]
        }
        data = json.loads(self.read("--github", "Owner/Portal", "--json"))
        self.assertEqual(self.github.call_count, 1)
        self.assertEqual(
            self.github.call_args.args[0],
            "repos/Owner/Portal/pulls?state=open&sort=created&direction=desc&per_page=25&page=1",
        )
        self.assertIn("map(", self.github.call_args.args[1])
        self.assertNotIn("private", self.output.getvalue())
        self.assertEqual(data["schema"], "dailies.open-pulls.v1")
        self.assertEqual(datetime.fromisoformat(data["observed_at"]).utcoffset().total_seconds(), 0)
        self.assertEqual((data["position"], data["next"], len(data["items"])), (1, 2, 25))
        self.assertEqual(data["items"][0]["head"]["repository"], "github.com/fork/portal")
        self.assertEqual(data["items"][0]["target"]["branch"], "release/2.1")
        self.assertTrue(data["items"][0]["draft"])
        out = self.read("--github", "owner/portal")
        self.assertIn("#1 · Draft", out)
        self.assertIn("#2 · Open", out)
        self.assertIn("Check next page with --page 2", out)
        self.github.return_value = {"items": []}
        self.assertIn(
            "No open pull requests on this page", self.read("--github", "owner/portal", "--page", "2")
        )
        self.assertTrue(self.github.call_args.args[0].endswith("&page=2"))
        self.assertNotIn("next page", self.output.getvalue())
        self.dc.assert_not_called()

    def test_data_center(self):
        self.dc.return_value = dc.page(
            [dc.pull(dc.branch(dc.HEAD, "patch", owner="~sam"))], end=False, nextPageStart=73
        )
        data = json.loads(self.read("--bitbucket-dc", "PORTAL/web", "--json"))
        self.dc.assert_called_once_with(
            dc.PREFIX + "/pull-requests", direction="INCOMING", state="OPEN", limit=25, start=0
        )
        self.assertEqual(data["repository"], dc.SITE + "/PORTAL/web")
        self.assertEqual(data["next"], 73)
        self.assertEqual(data["items"][0]["head"]["repository"], dc.SITE + "/~sam/web")
        self.assertNotIn("reviewers", self.output.getvalue())
        self.assertIsNone(data["items"][0]["draft"])
        self.dc.return_value = dc.page([dict(dc.pull(), fromRef=None)], start=73)
        text = self.read("--bitbucket-dc", "PORTAL/web", "--start", "73")
        self.assertIn("draft unknown · Source unknown", text)
        self.assertIn("release/2.1", text)
        self.assertNotIn("next page", text)
        self.github.assert_not_called()

    def test_rejected(self):
        with self.assertRaises(Error):
            open_pulls.discover(github_slug=None, bitbucket_dc=None, page=None, start=None)
        for args in (
            ("--github", "org/.."),
            ("--github", "X/Y", "--page", "0"),
            ("--github", "X/Y", "--start", "1"),
            ("--bitbucket-dc", "a/b/c"),
            ("--bitbucket-dc", "a/b", "--page", "1"),
            ("--bitbucket-dc", "a/b", "--start", "-1"),
        ):
            with self.subTest(args=args), self.assertRaises(Error):
                self.read(*args)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.read("--github", "X/Y", "--bitbucket-dc", "A/B")
        self.github.assert_not_called()
        self.dc.assert_not_called()

    def test_conflicting_lifecycle_rejects_entire_page(self):
        first = dict(github.pull(), state="open", merged=False)
        for conflict in (
            dict(merged=True),
            dict(merged=0),
            dict(merged_at="yesterday"),
            dict(closed_at="today"),
        ):
            self.github.return_value = {"items": [first, dict(first, number=8, **conflict)]}
            with self.subTest(conflict=conflict), self.assertRaisesRegex(Error, "Incomplete"):
                self.read("--github", "owner/portal", "--json")
            self.assertEqual(self.output.getvalue(), "")
        for conflict in (dict(open=False), dict(closed=True), dict(closedDate=123), dict(open=1)):
            self.dc.return_value = dc.page(
                [dict(dc.pull(), open=True, closed=False), dict(dc.pull(), id=13, **conflict)]
            )
            with self.subTest(conflict=conflict), self.assertRaisesRegex(Error, "Incomplete"):
                self.read("--bitbucket-dc", "PORTAL/web")
            self.assertEqual(self.output.getvalue(), "")

    def test_incomplete(self):
        row = dict(github.pull(), state="open")
        other = dict(row["target"], repo="other/portal")
        for raw in (
            None,
            {},
            {"items": {}},
            {"items": [row] * 26},
            {"items": [row, row]},
            {"items": [False]},
            *(
                {"items": [dict(row, **fields)]}
                for fields in (
                    dict(state="closed"),
                    dict(number=True),
                    dict(number=0),
                    dict(target=other),
                    dict(target=None),
                    dict(draft=1),
                )
            ),
        ):
            self.github.return_value = raw
            with self.subTest(raw=raw), self.assertRaises(Error):
                self.read("--github", "owner/portal", "--json")
            self.assertEqual(self.output.getvalue(), "")
        self.github.return_value = {"items": [row] * 25}
        with self.assertRaisesRegex(Error, "Incomplete"):
            self.read("--github", "owner/portal", "--page", str(2**31 - 1))
        for raw in (
            None,
            {},
            dc.page([dc.pull(state="MERGED")]),
            dc.page([], start=1),
            dc.page([], end=False, nextPageStart=0),
            dc.page([], end=False, nextPageStart=True),
        ):
            self.dc.return_value = raw
            with self.subTest(raw=raw), self.assertRaises(Error):
                self.read("--bitbucket-dc", "PORTAL/web")
            self.assertEqual(self.output.getvalue(), "")
