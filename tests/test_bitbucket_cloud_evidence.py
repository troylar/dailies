"""Bitbucket Cloud receipts must describe only the requested PR and pinned commits."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from dailies import bitbucket_cloud_evidence as cloud
from dailies import cli
from dailies.tracker import Error

HEAD, BASE, OTHER = "a" * 40, "b" * 40, "c" * 40
REF = "TEAM/web#7"
NOW = 1765000000


def branch(sha, name="feature", repo="team/web"):
    return dict(repository={"full_name": repo}, branch={"name": name}, commit={"hash": sha})


def pull(**extra):
    return dict(
        dict(id=7, state="OPEN", draft=False, source=branch(HEAD), destination=branch(BASE, "release/2")),
        **extra,
    )


def page(*values, **extra):
    return dict(values=list(values), **extra)


def commits(*hashes):
    return page(*[dict(hash=h) for h in hashes])


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, DAILIES_BITBUCKET_CLOUD_TOKEN=""))

    def observe(self, *responses):
        with patch.object(cloud.Cloud, "get", side_effect=responses) as get:
            record = cloud.refresh(REF, NOW)
        self.calls = get.call_args_list
        return record

    def test_exact(self):
        status = dict(key="unit", state="SUCCESSFUL", commit=dict(hash=HEAD))
        result = self.observe(pull(draft=True), page(status), commits(HEAD, OTHER), commits(BASE))
        self.assertEqual(result["pr_state"], "draft")
        self.assertNotIn("review", result)
        self.assertEqual(result["target"]["branch"], "release/2")
        self.assertEqual(result["comparison"], dict(ahead=2, behind=1, head=HEAD, target=BASE))
        self.assertEqual(result["checks"], [dict(head=HEAD, name="unit", state="passed")])
        self.assertEqual(
            [c.args[0] for c in self.calls],
            [
                "team/web/pullrequests/7",
                f"team/web/commit/{HEAD}/statuses",
                "team/web/commits",
                "team/web/commits",
            ],
        )
        for c, a, b in [(self.calls[2], HEAD, BASE), (self.calls[3], BASE, HEAD)]:
            self.assertEqual((c.kwargs["include"], c.kwargs["exclude"]), (a, b))
        r = self.observe(pull(), {}, commits(), commits(BASE))
        self.assertEqual((r["pr_state"], r["comparison"]["ahead"]), ("open", 0))

    def test_fork(self):
        result = self.observe(
            pull(source=branch(HEAD[:12], repo="Other/Fork"), destination=branch(BASE[:10]), draft=None),
            dict(hash=BASE),
            dict(hash=HEAD),
            page(dict(key="qa", state="FAILED")),
        )
        self.assertEqual(result["head"]["repository"], "bitbucket.org/other/fork")
        self.assertEqual(result["head"]["commit"], HEAD)
        self.assertEqual(result["checks"][0]["state"], "failed")
        self.assertEqual(self.calls[2].args[0], "other/fork/commit/" + HEAD[:12])
        self.assertEqual(self.calls[3].args[0], "other/fork/commit/" + HEAD + "/statuses")
        self.assertNotIn("comparison", result)
        self.assertNotIn("pr_state", result)

    def test_missing(self):
        for r in [
            {},
            pull(id=True),
            pull(id=8),
            pull(source=None),
            pull(destination=branch(BASE, repo="wrong/repo")),
            pull(source=branch(HEAD, repo="../repo")),
            pull(source=branch(HEAD, name=" ")),
            pull(source=branch("notahash")),
        ]:
            self.assertEqual(self.observe(r)["availability"], "partial")
        for resolved in [{}, dict(hash=BASE), dict(hash=HEAD[:15])]:
            self.assertEqual(
                self.observe(pull(source=branch(HEAD[:12])), resolved)["availability"], "partial"
            )
        for ref in (
            "../web#7",
            "team/web#01",
            "team/web#2147483648",
            "team/web#0",
            "team/web?a#3",
            "team/repo/other#1",
        ):
            with self.assertRaises(Error):
                cloud.refresh(ref, NOW)

    def test_page_bounds(self):
        for bad in [
            None,
            {},
            page(1, size=True),
            page(1, page=2),
            page(size=2),
            page(1, previous="x"),
            page(1, next="https://example.invalid"),
            page(1, 2),
        ]:
            self.assertIsNone(cloud.complete(bad, 1))
        for ahead, behind in [
            (commits(HEAD, HEAD), commits()),
            (commits(BASE), commits()),
            (commits(OTHER), commits()),
            (commits("abc"), commits()),
            (commits(), commits()),
            (commits(HEAD, OTHER), commits(BASE, OTHER)),
            (commits(HEAD), {}),
            (page(next="https://example.invalid"), commits(BASE)),
        ]:
            self.assertNotIn("comparison", self.observe(pull(), {}, ahead, behind))
        good = dict(key="unit", state="SUCCESSFUL")
        for bad in [
            page(good, good),
            page(dict(good, state="MISSING")),
            page(dict(good, commit={"hash": OTHER})),
            page(good, size=2),
            page(good, next="not followed"),
            page(None),
        ]:
            r = self.observe(pull(source=branch(BASE)), bad)
            self.assertEqual(r["checks"], [])
            self.assertEqual(r["comparison"]["behind"], 0)

    def test_network(self):
        with (
            patch.dict(os.environ, DAILIES_BITBUCKET_CLOUD_TOKEN="invalid value"),
            self.assertRaises(Error),
        ):
            cloud.Cloud()
        self.assertNotIn("Authorization", cloud.Cloud().headers)
        with (
            patch.dict(os.environ, DAILIES_BITBUCKET_CLOUD_TOKEN="example"),
            patch.object(cloud, "build_opener") as opener,
        ):
            c = cloud.Cloud()
            self.assertIsNone(opener.call_args.args[0].redirect_request(None, None, None, None, None, None))
            op = opener.return_value.open
            stream = op.return_value.__enter__.return_value
            for body in (b"[]", b"{", b"x" * (cloud.MAX_RESPONSE + 1)):
                stream.read.return_value = body
                self.assertEqual(c.get("team/web/pullrequests/7"), {})
            stream.read.return_value = b'{"id":7}'
            self.assertEqual(c.get("team/web/pullrequests/7", fields="id"), {"id": 7})
            req = op.call_args.args[0]
            self.assertEqual(req.get_method(), "GET")
            self.assertEqual(req.full_url, cloud.API + "team/web/pullrequests/7?fields=id")
            self.assertEqual(req.headers["Authorization"], "Bearer example")
            stream.read.assert_called_with(cloud.MAX_RESPONSE + 1)
            op.side_effect = URLError("unavailable")
            self.assertEqual(cloud.refresh(REF, NOW)["availability"], "partial")

    def test_cli(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, DAILIES_DB=str(Path(folder) / "work.db")),
            patch.object(
                cloud.Cloud, "get", side_effect=[pull(state="MERGED", source=branch(BASE)), page()]
            ) as get,
        ):
            with redirect_stdout(io.StringIO()):
                cli.main(["plan", "A", "Compare"])
                cli.main(["repo", "A", "--bitbucket-cloud", REF])
            with redirect_stdout(io.StringIO()) as out:
                cli.main(["repo", "A", "--json"])
            row = json.loads(out.getvalue())["observations"][0]
            self.assertEqual(row["provider"], "bitbucket-cloud")
            self.assertEqual(row["last_seen"]["pr_state"], "merged")
            self.assertEqual(get.call_count, 2)
