"""Exercise policy, untrusted receipts and a clean local Git checkout."""

import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, policy, preflight, preflight_import, rollouts, web
from dailies.storage import Store
from dailies.tracker import Error
from tests.test_repository_evidence import NOW, iso

RULES = {
    "changed_lines": {"mode": "required", "minimum": 95},
    "repository_lines": {"mode": "required", "no_regression": True},
    "repository_branches": {"mode": "advisory", "minimum": 80},
    "unit_tests": {"mode": "required"},
    "code_style": {"mode": "required"},
    "review_notes": {"mode": "disabled"},
}
REPO = "git.example.org/bitbucket/WEB/portal"
DIGEST = "1" * 64


def profile(**extra):
    return dict(revision="2", stages=["Build"], preflight=RULES, team="Web", digest=DIGEST, **extra)


def receipt(**kwargs):
    data = dict(
        version=1,
        repository=REPO,
        branch="feature",
        target_ref="refs/heads/main",
        head="a" * 40,
        target="b" * 40,
        observed_at=iso(NOW),
        policy=dict(digest=DIGEST, rollout=None),
        coverage={
            "changed_lines": {"head": [19, 20], "scope": "suite"},
            "repository_lines": {"head": [90, 100], "target": [9, 10], "scope": "suite"},
            "repository_branches": {"head": [70, 100], "scope": "suite"},
        },
        tests=dict(passed=12, failed=0, skipped=1, duration_ms=34),
        uncovered=[["src/api.py", 12]],
        checks={"code_style": "pass"},
    )
    data.update(kwargs)
    return data


class PreflightTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "preflight.db"
        self.source = self.root / "receipt.json"
        self.store = Store(self.db, clock=lambda: NOW)
        self.addCleanup(self.store.db.close)
        self.store.write("APP-42", "plan", "Riley", title="Sign in", profile=profile())
        self.store.write("OTHER", "plan", "Riley", title="Other")

    def evaluate(self, **changes):
        return preflight.evaluate(profile(), receipt(**changes), NOW)

    def invoke(self, *args, key="APP-42", quiet=True):
        output = io.StringIO()
        with (
            patch.dict(os.environ, {"DAILIES_DB": str(self.db)}),
            patch("dailies.storage.time.time", return_value=NOW),
            redirect_stdout(output),
        ):
            code = cli.main(["preflight", key, *(["--json"] if quiet else []), *args])
        return code, json.loads(output.getvalue()) if quiet else output.getvalue()

    def save(self, report):
        self.source.write_text(json.dumps(report), encoding="utf-8")

    def add(self, payload):
        self.store.write("APP-42", "record", "Riley", topic=preflight.TOPIC, payload=payload)

    def test_rules_and_rollouts(self):
        policy.validate({k: v for k, v in profile().items() if k not in ("team", "digest")})
        for invalid in (
            None,
            {},
            {"bad name": {}},
            {"foo": None},
            {"foo": {}},
            {"foo": {"mode": []}},
            {"foo": {"mode": "maybe"}},
            {"foo": {"mode": "required", "exec": "shell"}},
            {"changed_lines": {"mode": "required"}},
            {"changed_lines": {"mode": "required", "minimum": 101}},
            {"repository_lines": {"mode": "required", "no_regression": 1}},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(policy.ConfigError):
                preflight.validate_rules(invalid)
        base = profile()
        for name, rule in (
            ("changed_lines", {"mode": "required", "minimum": 97}),
            ("repository_lines", {"mode": "required", "minimum": 80, "no_regression": True}),
        ):
            rollouts.enforce_baseline(base, dict(base, preflight=dict(RULES, **{name: rule})))
        for name, rule in (
            ("changed_lines", {"mode": "advisory", "minimum": 99}),
            ("changed_lines", {"mode": "required", "minimum": 92}),
            ("repository_lines", {"mode": "required", "minimum": 99}),
        ):
            with self.assertRaises(policy.ConfigError):
                rollouts.enforce_baseline(base, dict(base, preflight=dict(RULES, **{name: rule})))
        for expires, hold in ((NOW + 1, "Team hold"), (NOW, None)):
            result = preflight.evaluate(
                profile(managed=dict(expires=expires, hold=hold, rollout=42)), receipt(), NOW
            )
            self.assertFalse(result["ready"])
            self.assertEqual(result["checks"][0]["state"], "stale")
            self.assertTrue(result["hold"])

    def test_thresholds_and_missing_metrics(self):
        self.assertTrue(self.evaluate()["ready"])
        self.assertFalse(self.evaluate(checks={})["ready"])
        self.assertFalse(self.evaluate(coverage={})["ready"])
        self.assertFalse(self.evaluate(tests={})["ready"])
        self.assertFalse(self.evaluate(tests=dict(passed=0, failed=1))["ready"])
        self.assertFalse(self.evaluate(tests=dict(passed=0, failed=0))["ready"])
        complete = receipt()["coverage"]
        for name, values, result in (
            ("changed_lines", {"head": [949, 1000]}, "fail"),
            ("changed_lines", {"head": [0, 0]}, "not_applicable"),
            ("repository_lines", {"head": [0, 0]}, "missing"),
            ("repository_lines", {"head": [90, 100]}, "missing"),
            ("repository_lines", {"head": [0, 100], "target": [1, 100]}, "fail"),
        ):
            chosen = dict(complete, **{name: values})
            statuses = {r["name"]: r["state"] for r in self.evaluate(coverage=chosen)["checks"]}
            self.assertEqual(statuses[name], result)

    def test_parse_receipt_and_fail_closed(self):
        for args in (
            {"x": 4},
            {"version": True},
            {"repository": "foo"},
            {"branch": []},
            {"target_ref": "HEAD"},
            {"head": None},
            {"policy": {"digest": DIGEST, "rollout": 0}},
            {"policy": {"digest": "0", "rollout": None}},
            {"observed_at": iso(NOW + 120)},
            {"coverage": {"x": {}}},
            {"coverage": {"changed_lines": {}}},
            {"coverage": {"changed_lines": {"head": [2, 1], "scope": "suite"}}},
            {"coverage": {"changed_lines": {"head": [2, 2], "scope": None}}},
            {"coverage": {"changed_lines": {"head": [19, 20], "target": [19, 20], "scope": "suite"}}},
            {"coverage": {"changed_lines": {"head": [20, 20], "scope": "suite"}}},
            {"uncovered": [["api", -1]]},
            {"uncovered": [["api", 1], ["api", 1]]},
            {"tests": {"failed": 0}},
            {"tests": dict(passed=True, failed=0, skipped=0, duration_ms=0)},
            {"checks": {"code_style": []}},
            {"checks": {"code_style": "missing"}},
        ):
            with self.subTest(args=args), self.assertRaises(Error):
                preflight.validate_receipt(receipt(**args), NOW)
        self.assertEqual(
            preflight.validate_receipt(receipt(policy={"digest": DIGEST, "rollout": 42}), NOW)["policy"][
                "rollout"
            ],
            42,
        )

    def test_web_and_cli_observations(self):
        self.assertEqual(self.invoke()[1]["pending"]["blocking"], 4)
        self.assertFalse(self.invoke(key="OTHER")[1]["configured"])
        self.assertIn("No saved observations", self.invoke(quiet=False)[1])
        with self.assertRaisesRegex(Error, "Unknown feature"):
            self.invoke(key="NONE")
        with self.assertRaisesRegex(Error, "no Preflight"):
            self.invoke("--from", str(self.source), key="OTHER")
        for data in (b"\xff", b"x" * (preflight.REPORT_LIMIT + 1)):
            self.source.write_bytes(data)
            with self.assertRaises(Error):
                self.invoke("--from", str(self.source))
        self.save(receipt(policy=dict(digest="2" * 64, rollout=None)))
        with self.assertRaisesRegex(Error, "different policy"):
            self.invoke("--from", str(self.source))
        self.save(receipt())
        self.assertTrue(self.invoke("--from", str(self.source))[1]["observations"][0]["ready"])
        self.add(receipt(observed_at=iso(NOW - 10), checks={"code_style": "fail"}))
        self.add(receipt(observed_at=iso(NOW - 15)))
        self.add(receipt(repository="github.com/org/ui", observed_at=iso(NOW - 5)))
        self.add(receipt(head="?"))
        result = web.view(self.db, "key=APP-42", None, False)[2]["issue"]["preflight"]
        self.assertEqual(result["count"], 2)
        self.assertTrue(result["observations"][0]["ready"])
        self.assertIn("code_style: pass", self.invoke(quiet=False)[1])
        self.add(receipt(checks={"code_style": "fail"}))
        self.assertFalse(self.invoke()[1]["observations"][0]["ready"])
        self.assertIn("Conflicting", self.invoke(quiet=False)[1])
        with patch.object(preflight.subprocess, "run", side_effect=OSError):
            with self.assertRaisesRegex(Error, "Unable to read"):
                self.invoke("--worktree", str(self.root), "--repository", REPO)

    def test_bound_revision(self):
        from dailies import repository_evidence
        from tests.test_repository_evidence import report

        ref = "example/api#14"
        base = receipt(
            repository="github.com/example/api",
            branch="fix/reset",
            target_ref="refs/remotes/origin/release/2.1",
        )
        self.save(base)
        with self.assertRaisesRegex(Error, "requires --from"):
            self.invoke("--pr", ref)
        with self.assertRaisesRegex(Error, "matching head"):
            self.invoke("--pr", ref, "--from", str(self.source))
        with self.assertRaisesRegex(Error, "Match the receipt"):
            self.invoke("--pr", "another/repo#14", "--from", str(self.source))
        self.add(dict(base, pr=ref))

        def current():
            return self.invoke()[1]["observations"][0]

        self.assertFalse(current()["ready"])
        self.store.write("APP-42", "pr", "Riley", ref=ref, head="a" * 40)
        item = self.invoke("--pr", ref, "--from", str(self.source))[1]["observations"][0]
        self.assertTrue(item["ready"])
        self.assertEqual((item["results"], item["checkout"]), ("reported", "unchecked"))

        def observe(data):
            self.store.write("APP-42", "record", "Riley", topic=repository_evidence.TOPIC, payload=data)

        observe(report(NOW - 5))
        self.assertTrue(current()["ready"])
        self.assertIsNone(
            preflight.check_binding(
                dict(base, pr=ref, target_ref="refs/heads/release/2.1"),
                self.store.read("APP-42"),
                {
                    ("github.com/example/api", 14): dict(
                        state="available", last_seen=dict(report(), pr_state="open")
                    )
                },
            )
        )
        observe(dict(report(NOW - 4), pr_state="closed"))
        self.assertIn("no longer open", current()["hold"])
        changed = report(NOW - 3)
        changed["target"]["commit"] = "c" * 40
        observe(changed)
        self.assertIn("differs", current()["hold"])
        observe(report(NOW - 3))
        self.assertIn("Refresh", current()["hold"])
        observe(report(NOW - 2, name="github.com/EXAMPLE/api"))
        self.assertIn("Refresh", current()["hold"])
        self.store.write("APP-42", "pr", "Riley", ref=ref, head="b" * 40)
        item = current()
        self.assertFalse(item["ready"])
        self.assertIn("head changed", item["hold"])
        self.assertEqual(item["checks"][0]["state"], "stale")
        self.assertEqual(
            web.view(self.db, "key=APP-42", None, False)[2]["issue"]["preflight"]["observations"][0], item
        )
        self.assertEqual(self.store.read("APP-42").counts(), (0, 0))

    def test_host_qualified_pr_and_lifecycle(self):
        ref = REPO + "#42"
        self.store.write("APP-42", "pr", "Riley", ref=ref, head="a" * 40)
        self.save(receipt(pr=ref))
        from dailies import repository_evidence
        from tests.test_repository_evidence import report

        observation = report(provider="bitbucket-data-center", name=REPO, number=42)
        observation["head"].update(branch="feature", repository=REPO)
        observation["target"]["branch"] = "main"
        self.store.write("APP-42", "record", "Riley", topic=repository_evidence.TOPIC, payload=observation)
        with self.assertRaisesRegex(Error, "Different PR"):
            self.invoke("--pr", REPO + "#43", "--from", str(self.source))
        item = self.invoke("--from", str(self.source))[1]["observations"][0]
        self.assertTrue(item["ready"])
        self.store.write("APP-42", "pr", "Riley", ref=ref, status="merged")
        self.assertIn("no longer open", self.invoke()[1]["observations"][0]["hold"])

    def test_checkout_and_real_import(self):
        repo = self.root / "git"
        repo.mkdir()

        def git(*args):
            return subprocess.check_output(
                [
                    "git",
                    "-C",
                    str(repo),
                    "-c",
                    "user.name=Test",
                    "-c",
                    "user.email=test@example.org",
                    *args,
                ],
                stderr=subprocess.PIPE,
                text=True,
            ).strip()

        git("init", "-b", "main")
        file = repo / "api.py"
        file.write_text("old = True\n", encoding="utf-8")
        git("add", "api.py")
        git("commit", "-m", "Initial")
        base = git("rev-parse", "HEAD")
        git("switch", "-c", "feature")
        file.write_text("old = True\nnew = True\n", encoding="utf-8")
        git("commit", "-am", "Exercise feature coverage")
        head = git("rev-parse", "HEAD")
        data = receipt(head=head, target=base)
        for key in ("coverage", "uncovered", "tests"):
            data.pop(key)
        self.save(data)
        report = self.root / "coverage.json"
        baseline = self.root / "baseline.json"
        coverage = dict(
            totals=dict(covered_lines=2, num_statements=2, covered_branches=0, num_branches=0),
            files={"api.py": dict(executed_lines=[1, 2], missing_lines=[])},
        )
        report.write_text(json.dumps(coverage), encoding="utf-8")
        baseline.write_text(json.dumps(coverage), encoding="utf-8")
        junit = self.root / "suite.xml"
        junit.write_text(
            '<testsuites><testsuite><testcase time="0.4"/><testcase><skipped/></testcase></testsuite></testsuites>',
            encoding="utf-8",
        )
        options = ("--worktree", str(repo), "--repository", REPO)
        self.assertEqual(self.invoke(*options)[0], 1)
        code, result = self.invoke(
            *options,
            "--from",
            str(self.source),
            "--coverage-json",
            str(report),
            "--baseline-json",
            str(baseline),
            "--scope",
            "Unit",
            "--junit-xml",
            str(junit),
        )
        self.assertEqual(code, 0)
        self.assertTrue(result["ready_to_push"])
        self.assertEqual(result["observations"][0]["checkout"], "matched")
        self.assertEqual(result["observations"][0]["results"], "reported")
        self.assertEqual(self.invoke()[1]["observations"][0]["checkout"], "unchecked")
        imported = result["observations"][0]["report"]
        self.assertEqual(imported["coverage"]["changed_lines"]["head"], [1, 1])
        self.assertEqual(imported["tests"], dict(passed=1, failed=0, skipped=1, duration_ms=400))
        self.save(dict(data, repository="github.com/different/repo"))
        with self.assertRaisesRegex(Error, "matching the receipt"):
            self.invoke(*options, "--from", str(self.source))
        self.save(dict(data, observed_at=iso(NOW - 100)))
        self.assertEqual(self.invoke(*options, "--from", str(self.source))[0], 1)
        self.save(data)
        file.write_text("dirty = True\n", encoding="utf-8")
        self.assertEqual(self.invoke(*options)[0], 1)
        with self.assertRaisesRegex(Error, "clean checkout"):
            self.invoke(
                *options, "--from", str(self.source), "--coverage-json", str(report), "--scope", "Unit"
            )
        git("commit", "-am", "Advance head")
        self.assertEqual(self.invoke(*options, quiet=False)[0], 1)
        self.assertEqual(self.invoke("--worktree", str(repo), "--repository", "github.com/org/else")[0], 1)
        git("update-ref", "refs/heads/main", head)
        self.assertEqual(self.invoke(*options)[0], 1)

    def test_invalid_options(self):
        for args in (
            ("--baseline-json", "x"),
            ("--scope", "x"),
            ("--coverage-json", "x"),
            ("--worktree", "."),
            ("--junit-xml", "x"),
        ):
            with self.subTest(args=args), self.assertRaises(Error):
                self.invoke(*args)
        self.save(receipt())
        with self.assertRaisesRegex(Error, "via the receipt"):
            self.invoke("--from", str(self.source), "--junit-xml", "x")
        with patch.object(preflight, "matches_checkout", return_value=True):
            with self.assertRaisesRegex(Error, "via the receipt"):
                self.invoke(
                    "--from",
                    str(self.source),
                    "--coverage-json",
                    "x",
                    "--scope",
                    "Unit",
                    "--worktree",
                    ".",
                    "--repository",
                    REPO,
                )


class ImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "report"
        self.baseline = self.file.with_suffix(".base")

    def test_git_patch(self):
        patch_text = (
            "diff --git a/api.py b/api.py\n+++ b/api.py\n@@ -0,0 +1,2 @@\n+++ "
            "added text\n@@ -8,1 +8 @@\n+code\ndiff --git a/old b/old\n+++ /dev/null\n@@ -1 +0,0 @@\n"
        )
        self.assertEqual(
            preflight_import.changed_ranges(patch_text), {"api.py": [range(1, 3), range(8, 9)]}
        )
        for bad in ('+++ "b/quoted"\n@@ -0,0 +1 @@', "@@ -0,0 +1 @@"):
            with self.assertRaises(Error):
                preflight_import.changed_ranges(bad)

    def test_invalid_coverage_and_uninstrumented_file(self):
        for raw in ("?", "[]", "{}"):
            self.file.write_text(raw, encoding="utf-8")
            with self.assertRaises(Error):
                preflight_import.read_json(self.file)
        good = dict(
            totals=dict(covered_lines=0, num_statements=1),
            files={"api.py": dict(executed_lines=[], missing_lines=[2, 10])},
        )
        self.file.write_text(json.dumps(good), encoding="utf-8")
        self.baseline.write_text(json.dumps(dict(totals={}, files={})), encoding="utf-8")
        with patch.object(
            preflight_import, "git", side_effect=["base", "Binary files a/code and b/code differ"]
        ):
            self.assertNotIn(
                "changed_lines",
                preflight_import.measure(receipt(), ".", self.file, None, "Unit")["coverage"],
            )
        for git_results in ([None], ["base", None]):
            with patch.object(preflight_import, "git", side_effect=git_results), self.assertRaises(Error):
                preflight_import.measure(receipt(), ".", self.file, None, "Unit")
        for path, expected in (("api.py", [0, 1]), ("missing.py", None)):
            with patch.object(
                preflight_import, "git", side_effect=["base", f"+++ b/{path}\n@@ -0,0 +2 @@"]
            ):
                result = preflight_import.measure(receipt(), ".", self.file, None, "Unit")
            self.assertEqual(result["coverage"].get("changed_lines", {}).get("head"), expected)
        for bad in (
            {"files": [], "totals": good["totals"]},
            {"files": {"api.py": {}}, "totals": good["totals"]},
            {"files": {"api.py": {"executed_lines": [0]}}, "totals": good["totals"]},
        ):
            self.file.write_text(json.dumps(bad), encoding="utf-8")
            with patch.object(preflight_import, "git", side_effect=["base", "+++ b/api.py\n@@ -0,0 +2 @@"]):
                with self.assertRaises(Error):
                    preflight_import.measure(receipt(), ".", self.file, None, "Unit")
        self.file.write_text(json.dumps(good), encoding="utf-8")
        with patch.object(preflight_import, "git", side_effect=["base", ""]):
            with self.assertRaisesRegex(Error, "instrumentation"):
                preflight_import.measure(receipt(), ".", self.file, self.baseline, "Unit")

    def test_junit_validation(self):
        for bad in (
            '<testsuite tests="2" failures="1"><testcase/></testsuite>',
            "<bad/>",
            "<bad>",
            "<!DOCTYPE x><testsuites/>",
            '<testsuite><testcase time="NaN"/></testsuite>',
            '<testsuite><testcase time="x"/></testsuite>',
        ):
            self.file.write_text(bad, encoding="utf-8")
            with self.assertRaises(Error):
                preflight_import.junit(self.file)
        self.file.write_text(
            '<testsuite><testcase time="1"><error/></testcase></testsuite>', encoding="utf-8"
        )
        self.assertEqual(
            preflight_import.junit(self.file), dict(passed=0, failed=1, skipped=0, duration_ms=1000)
        )
