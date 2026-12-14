"""Exercise Data Center repositories, revisions, and conservative observations."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from dailies import bitbucket_dc_evidence as dc
from dailies import cli
from dailies import repository_evidence as evidence
from dailies.tracker import Error

NOW = 1765000000
HEAD, BASE, OTHER = "a" * 40, "b" * 40, "c" * 40
BASE_URL = "https://git.example.org:8443/stash"
SITE = "git.example.org:8443/stash"
ENV = {"DAILIES_BITBUCKET_DC_URL": BASE_URL}
PREFIX = "/rest/api/latest/projects/PORTAL/repos/web"


def branch(commit, name, owner="PORTAL", repo="web"):
    return {
        "repository": {"project": {"key": owner}, "slug": repo},
        "id": "refs/heads/" + name,
        "latestCommit": commit,
    }


def pull(source=None, target=None, state="OPEN"):
    return {
        "id": 12,
        "state": state,
        "fromRef": source if source is not None else branch(HEAD, "fix-email"),
        "toRef": target if target is not None else branch(BASE, "release/2.1"),
        "reviewers": [{"approved": True, "lastReviewedCommit": OTHER}],
    }


def page(values, start=0, end=True, **extra):
    return {"values": values, "start": start, "size": len(values), "isLastPage": end, **extra}


class DataCenterEvidenceTest(unittest.TestCase):
    def test_pr_target_paged_immutable_comparison_and_builds(self):
        replies = iter(
            [
                pull(),
                page(
                    [
                        {"key": "test", "state": "FAILED", "projectKey": "PORTAL", "repositorySlug": "web"},
                        {"key": "build", "state": "INPROGRESS"},
                    ]
                ),
                page([{"id": HEAD}], end=False, nextPageStart=143),
                page([{"id": OTHER}], start=143),
                page([{"id": BASE}]),
            ]
        )
        calls = []

        def request(endpoint, **params):
            calls.append((endpoint, params))
            return next(replies)

        result = dc.refresh("PORTAL/web#12", NOW, request, ENV)
        self.assertEqual(result["availability"], "available")
        self.assertEqual(result["target"]["branch"], "release/2.1")
        self.assertEqual(result["target"]["repository"], SITE + "/PORTAL/web")
        self.assertEqual(result["pr_state"], "open")
        self.assertEqual(result["comparison"], {"head": HEAD, "target": BASE, "ahead": 2, "behind": 1})
        self.assertEqual([row["state"] for row in result["checks"]], ["failed", "pending"])
        self.assertTrue(all(row["head"] == HEAD for row in result["checks"]))
        self.assertNotIn("review", result)
        self.assertEqual(calls[0], (PREFIX + "/pull-requests/12", {}))
        self.assertEqual(calls[1], (f"/rest/build-status/latest/commits/{HEAD}", {"start": 0, "limit": 32}))
        self.assertEqual(
            calls[3], (PREFIX + "/compare/commits", {"from": HEAD, "to": BASE, "start": 143, "limit": 100})
        )
        self.assertEqual(calls[4][1]["from"], BASE)

    def test_forks_and_unknown_provider_data(self):
        for ref in ("https://other/stash/PORTAL/web#12", "PORTAL/..#12", "PORTAL/web#3000000000"):
            with self.subTest(ref=ref), self.assertRaises(Error):
                dc.refresh(ref, NOW, environment=ENV)
        invalid = (
            None,
            {"id": 7},
            dict(pull(), fromRef="invalid"),
            pull(target=branch(BASE, "release", "OTHER")),
            pull(source={"repository": {"project": None}, "latestCommit": HEAD, "id": "refs/heads/fork"}),
            pull(source=branch(HEAD[:8], "abbreviated")),
            pull(source=branch(HEAD, "")),
        )
        for body in invalid:
            with self.subTest(body=body):
                result = dc.refresh("PORTAL/web#12", NOW, lambda _, body=body: body, ENV)
                self.assertEqual(result["availability"], "partial")
                self.assertNotIn("target", result)
        for same_commit in (False, True):
            replies = iter(
                [
                    pull(
                        branch(HEAD, "fork", "~BILL"), branch(HEAD if same_commit else BASE, "devel"), "bad"
                    ),
                    None,
                ]
            )
            result = dc.refresh("PORTAL/web#12", NOW, lambda *_, replies=replies, **kw: next(replies), ENV)
            self.assertEqual(result["head"]["repository"], SITE + "/~BILL/web")
            self.assertNotIn("pr_state", result)
            self.assertEqual("comparison" in result, same_commit)
            if same_commit:
                self.assertEqual(result["comparison"]["behind"], 0)
        for first_page in (None, page([])):
            replies = iter([pull(), None, first_page, None])
            result = dc.refresh("PORTAL/web#12", NOW, lambda *_, replies=replies, **kw: next(replies), ENV)
            self.assertNotIn("comparison", result)

    def test_bounded_paging_and_build_status_validation(self):
        sequences = (
            [None],
            [page([], start=1)],
            [page([], end=False, nextPageStart=0)],
            [page([{}])],
            [page([{"id": HEAD}, {"id": HEAD}])],
            [page([{"id": HEAD}] * 101)],
            [page([], start=i, end=False, nextPageStart=i + 1) for i in range(3)],
        )
        for pages in sequences:
            with self.subTest(pages=pages):
                replies = iter(pages)
                self.assertIsNone(
                    dc.unique_commits(lambda *_, replies=replies, **kw: next(replies), PREFIX, HEAD, BASE)
                )
        head = {"commit": HEAD, "repository": SITE + "/PORTAL/web"}
        for response in (None, page([], end=False), dict(page([]), size=1)):
            self.assertEqual(dc.build_statuses(response, head), [])
        builds = [
            {"key": "dup", "state": "SUCCESSFUL"},
            {"key": "dup", "state": "FAILED"},
            {"key": "cancel", "state": "CANCELLED"},
            {"key": "unknown", "state": "not-a-state"},
            None,
            {"key": "wrong", "state": "FAILED", "projectKey": "OTHER"},
        ]
        self.assertEqual(
            dc.build_statuses(page(builds[:3] + builds[5:]), head),
            [{"name": "cancel", "head": HEAD, "state": "stopped"}],
        )

        self.assertEqual(dc.build_statuses(page(builds), head), [])
        self.assertEqual(dc.build_statuses(page([None]), head), [])

    def test_configured_origin_and_read_only_transport(self):
        self.assertEqual(dc.instance_url(BASE_URL + "/"), (BASE_URL, SITE))
        self.assertEqual(
            dc.instance_url("https://Git.Example.Org:443/"), ("https://git.example.org", "git.example.org")
        )
        for value in (
            "",
            "http://git.example.org",
            "https://user:secret@git.example.org",
            "https://git.example.org/stash?foo=x",
            "https://git.example.org/stash#option",
            "https://git.example.org/stash/../other",
            "https://git.example.org:80000/stash",
        ):
            with self.subTest(value=value), self.assertRaises(Error):
                dc.instance_url(value)
        self.assertFalse(evidence.is_repository("git.example.org:99999/PORTAL/web", data_center=True))
        self.assertFalse(evidence.is_repository("git.example.org/stash/PORTAL/web"))
        self.assertFalse(evidence.is_repository("git.example.org/stash/../web", data_center=True))
        self.assertIsNone(dc.NoRedirect().redirect_request(None, None, 302, "", {}, "https://elsewhere"))
        opener = MagicMock()
        response = opener.open.return_value.__enter__.return_value
        with patch("dailies.bitbucket_dc_evidence.build_opener", return_value=opener):
            client = dc.DataCenter(BASE_URL, "test-token")
            with self.assertRaisesRegex(Error, "access token"):
                dc.DataCenter(BASE_URL, "with whitespace")
            with self.assertRaisesRegex(Error, "API path"):
                client.get("@elsewhere")
            path = PREFIX + "/pull-requests/12"
            response.read.return_value = b'{"id":12}'
            self.assertEqual(client.get(path), {"id": 12})
            sent = opener.open.call_args.args[0]
            self.assertEqual(sent.get_method(), "GET")
            self.assertEqual(sent.full_url, BASE_URL + path)
            self.assertEqual(sent.get_header("Authorization"), "Bearer test-token")
            client = dc.DataCenter(BASE_URL, "")
            for raw in (b"null", b"broken", b" " * (dc.MAX_RESPONSE + 1)):
                response.read.return_value = raw
                self.assertIsNone(client.get(path))
            self.assertIsNone(opener.open.call_args.args[0].get_header("Authorization"))
            response.read.side_effect = dc.HTTPException()
            self.assertIsNone(client.get(path))
            opener.open.side_effect = URLError("Unavailable")
            self.assertIsNone(client.get(path))

    def test_cli_imports_data_center_observation(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "db"
            environment = {**ENV, "DAILIES_DB": str(db)}
            with patch.dict(os.environ, environment), redirect_stdout(io.StringIO()):
                cli.main(["plan", "A", "Reset email"])
            with patch.dict(os.environ, environment):
                with patch(
                    "dailies.bitbucket_dc_evidence.DataCenter.get",
                    side_effect=[pull(branch(HEAD, "fix"), branch(HEAD, "release"), "MERGED"), None],
                ):
                    with redirect_stdout(io.StringIO()) as output:
                        cli.main(["repo", "A", "--bitbucket-dc", "PORTAL/web#12", "--json"])
                row = json.loads(output.getvalue())["observations"][0]
                self.assertEqual(row["provider"], "bitbucket-data-center")
                self.assertEqual(row["last_seen"]["pr_state"], "merged")
                self.assertTrue(row["last_seen"]["comparison_matches"])
