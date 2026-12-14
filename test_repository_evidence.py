"""Verify imported observations, invalid data and local delivery isolation."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from dailies import cli, web
from dailies import repository_evidence as repo
from dailies.storage import Store
from dailies.tracker import Error

NOW = 1765000000
HEAD, TARGET, OLD = "a" * 40, "b" * 40, "f" * 40


def iso(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat()


def report(when=NOW, *, provider="github", name="github.com/example/api", number=14):
    return {
        "version": 1,
        "provider": provider,
        "repository": name,
        "number": number,
        "observed_at": iso(when),
        "availability": "available",
        "head": {"repository": "github.com/contributor/api", "branch": "fix/reset", "commit": HEAD},
        "target": {"repository": name, "branch": "release/2.1", "commit": TARGET},
        "comparison": {"head": HEAD, "target": TARGET, "ahead": 2, "behind": 3},
        "review": {"head": OLD, "state": "approved"},
        "checks": [
            {"name": "unit tests", "head": HEAD, "state": "failed"},
            {"name": "integration", "head": OLD, "state": "passed"},
        ],
    }


def unavailable(observation, state, when):
    result = {key: observation[key] for key in repo.ROOT}
    return dict(result, availability=state, observed_at=iso(when))


class RepositoryEvidenceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "data.db"
        self.source = self.path.with_suffix(".yaml")
        self.store = Store(self.path, clock=lambda: NOW)
        self.addCleanup(self.store.db.close)
        self.store.write("A", "plan", "Sam", title="Reset", project="Portal")
        self.store.write("A", "pr", "Sam", ref="example/api#14", status="draft")

    def add(self, observation):
        self.store.write("A", "record", "Sam", topic=repo.TOPIC, payload=observation)

    def test_evidence_preserves_last_report_and_ignores_older_arrival(self):
        first = report(NOW - 120)
        self.add(first)
        self.add(unavailable(first, "offline", NOW - 40))
        self.add(report(NOW - 90))
        bb = report(NOW - 10, provider="bitbucket-data-center", name="git.example.org/team/ui", number=2)
        bb["comparison"]["target"] = OLD
        self.add(bb)
        self.add(report(NOW - 40, provider="bitbucket-cloud", name="bitbucket.org/example/web", number=9))
        no_receipt = report(NOW - 3, name="github.com/example/no-data", number=7)
        self.add(unavailable(no_receipt, "partial", NOW - 3))
        self.add({"version": 0, "not_a_valid_observation": True})
        self.add(first)
        rows = repo.evidence(self.store.read("A"), NOW)
        self.assertEqual(rows["count"], 4)
        by_id = {item["number"]: item for item in rows["observations"]}
        self.assertIsNone(by_id[7]["last_seen"])
        self.assertEqual(by_id[14]["state"], "offline")
        receipt = by_id[14]["last_seen"]
        self.assertEqual(receipt["observed_at"], iso(NOW - 90))
        self.assertTrue(receipt["comparison_matches"])
        self.assertFalse(receipt["review_matches"])
        self.assertEqual([check["matches"] for check in receipt["checks"]], [True, False])
        self.assertFalse(by_id[2]["last_seen"]["comparison_matches"])
        self.assertEqual(repo.evidence(self.store.read("A"), NOW + 3600, 1)["count"], 4)
        data = web.view(self.path, "key=A", None, False)[2]["issue"]
        self.assertEqual(data["repositories"]["count"], 4)
        self.assertEqual(data["prs"][0]["status"], "draft")
        self.assertFalse(data["delivery"]["finished"])

    def test_observation_conflict_and_age_neither_update_local_state(self):
        original = report(NOW - 100)
        self.add(original)
        self.assertEqual(repo.evidence(self.store.read("A"), NOW)["observations"][0]["state"], "available")
        self.assertEqual(
            repo.evidence(self.store.read("A"), NOW + 3600)["observations"][0]["state"], "stale"
        )
        self.add(dict(original, review={"head": HEAD, "state": "pending"}))
        self.assertEqual(repo.evidence(self.store.read("A"), NOW)["observations"][0]["state"], "conflict")

        self.add(unavailable(original, "offline", NOW))
        self.assertIsNone(repo.evidence(self.store.read("A"), NOW)["observations"][0]["last_seen"])

    def test_missing_comparison_review_and_checks_stay_unknown(self):
        snapshot = report()
        for field in ("comparison", "review", "checks"):
            del snapshot[field]
        self.add(snapshot)
        receipt = repo.evidence(self.store.read("A"), NOW)["observations"][0]["last_seen"]
        self.assertIsNone(receipt["comparison"])
        self.assertIsNone(receipt["review"])
        self.assertEqual(receipt["checks"], [])

    def test_observation_and_local_clock_use_the_same_precision(self):
        recorded = NOW + 0.0000007
        observed = iso(recorded)
        self.assertGreater(datetime.fromisoformat(observed).timestamp(), recorded)
        self.assertEqual(repo.validate(report(recorded), recorded)["observed_at"], observed)
        with self.assertRaisesRegex(Error, "future"):
            repo.validate(report(recorded + 0.000002), recorded)

    def test_validation_and_strict_input_formats(self):
        good = report()
        self.assertEqual(repo.validate(good, NOW)["observed_at"], iso(NOW))
        yaml_date = dict(good, observed_at=datetime.fromtimestamp(NOW, timezone.utc))
        self.assertEqual(repo.validate(yaml_date, NOW), good)
        malformed = [
            [],
            dict(good, availability="mystery"),
            dict(good, availability="offline"),
            dict(good, credential="not stored"),
            dict(good, version=True),
            dict(good, provider="custom"),
            dict(good, repository="https://token@github.com/example/api"),
            dict(good, number=0),
            dict(good, observed_at=iso(NOW + 1)),
            dict(good, observed_at="2026-01-01T00:00:00"),
            dict(good, head={"repository": "github.com/foo/bar", "branch": "head", "commit": "a"}),
            dict(good, target=dict(good["target"], repository="github.com/foo/wrong")),
            dict(good, comparison=dict(good["comparison"], behind=-1)),
            dict(good, review=dict(good["review"], state="bad")),
            dict(good, checks=[good["checks"][0]] * 33),
            dict(good, checks=[good["checks"][0]] * 2),
        ]
        for document in malformed:
            with self.subTest(document=document), self.assertRaises(Error):
                repo.validate(document, NOW)
        self.source.write_text("version: 1\nversion: 1\n", encoding="utf-8")
        with self.assertRaisesRegex(Error, "YAML or JSON"):
            repo.import_file(self.store, "A", "Sam", "Sam", self.source)
        self.source.write_bytes(b" " * (repo.MAX_FILE + 1))
        with self.assertRaisesRegex(Error, "64 KiB"):
            repo.import_file(self.store, "A", "Sam", "Sam", self.source)

    def test_cli_json_and_output(self):
        held = report(NOW - 30)
        no_data = unavailable(report(NOW - 20, number=19), "offline", NOW - 20)
        with patch.dict(os.environ, {"DAILIES_DB": str(self.path)}):
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.main(["repo", "A"]), 0)
            self.assertIn("No repository observations", output.getvalue())
            with self.assertRaisesRegex(Error, "Unknown feature"):
                cli.main(["repo", "Missing"])
            self.source.write_text(json.dumps(held), encoding="utf-8")
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.main(["repo", "A", "--from", str(self.source), "--json"]), 0)
            self.assertEqual(json.loads(output.getvalue())["observations"][0]["number"], 14)
            self.source.write_text(json.dumps(no_data), encoding="utf-8")
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.main(["repo", "A", "--from", str(self.source)]), 0)
            self.assertIn("2 ahead", output.getvalue())
            self.assertIn("#19", output.getvalue())
