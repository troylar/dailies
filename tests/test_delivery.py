"""Regression tests for the delivery model and its public integration surfaces."""

import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import policy, reports
from dailies.hooks import dispatch
from dailies.publishing import publish
from dailies.storage import Store
from dailies.tracker import IDLE, Error

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "examples/teams.yaml"


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.db = self.folder / "test.db"
        self.store = Store(self.db)
        self.addCleanup(self.store.db.close)
        self.send(0, "plan", title="A < B & C", project="Demo")

    def send(self, t, kind, user="Riley", **fields):
        return self.store.write("X", kind, "Codex", now=t, user=user, **fields)

    def test_stages_snapshot_and_reopen(self):
        self.send(1, "stages", names=["review", "ship"], project_default=True)
        self.store.write("Y", "plan", "A", now=2, title="Next", project="Demo")
        self.store.defaults("Demo", ["release"])
        self.store.write("Z", "plan", "A", now=2, title="Latest", project="Demo")
        self.assertEqual(self.store.read("Y").delivery.summary()["next"], "review")
        self.assertEqual(self.store.read("Z").delivery.summary()["next"], "release")
        self.assertEqual(self.store.defaults("Demo", clear=True), [])
        with self.assertRaises(Error):
            self.send(2, "stage", name="ship")
        self.send(3, "stage", name="review")
        self.send(4, "stage", name="ship")
        self.assertEqual(self.store.read("X").times(30)["elapsed"], 4)
        self.send(5, "stage", name="review", reopen=True)
        self.assertEqual(self.store.read("X").delivery.index, 0)

    def test_waiting_and_overlap(self):
        self.send(1, "stages", names=["release"])
        self.send(2, "pr", ref="a/b#1", status="review")
        self.send(4, "begin", lane="ci", name="tests")
        self.send(5, "pr", ref="a/b#1", status="review")
        self.send(8, "end", lane="ci", name="tests", outcome="ok")
        self.send(10, "stage", name="release", wait="approval")
        self.send(11, "suspend")
        self.send(12, "pr", ref="a/b#1", status="approved")
        self.send(13, "resume")
        self.send(14, "stage", name="release")
        times = self.store.read("X").times(20, detailed=True)
        self.assertEqual(
            [times[k] for k in ("active", "wait_only", "paused", "untracked", "elapsed")], [4, 6, 2, 2, 14]
        )
        self.assertEqual(times["review_wait"], 9)

    def test_stale_stop_and_retry(self):
        self.send(1, "stages", names=["ship"])
        self.send(2, "begin", name="review", lane="qa")
        self.send(86400, "end", name="review", lane="qa", user="Sam", outcome="stopped")
        f = self.store.read("X")
        self.assertEqual(f.times(86401)["active"], IDLE)
        self.assertIn("qa/review stopped", reports.overview(f, 86401)["blocked"])
        with self.assertRaisesRegex(Error, "qa/review"):
            self.send(86401, "stage", name="ship")
        self.send(86402, "begin", name="review", lane="qa")
        self.send(86403, "end", name="review", lane="qa", outcome="ok")
        self.send(86404, "stage", name="ship")

    def test_handoff_and_session_expiry(self):
        self.send(1, "session", operation="start", session="design")
        self.send(2, "begin", name="plan", lane="ci")
        with self.assertRaises(Error):
            self.send(3, "session", operation="stop", session="design", detail="interrupted")
        self.send(4, "end", name="plan", lane="ci", outcome="ok")
        self.send(5, "session", operation="handoff", session="design", detail="Build next")
        cache = {}
        self.store.refresh(cache)
        self.assertEqual(reports.attention_items(cache.values(), 6)[0]["kind"], "handoff")
        self.send(7, "session", user="Sam", operation="start", session="build", source="design")
        with self.assertRaises(Error):
            self.send(8, "session", operation="start", session="other", source="design")
        self.store.refresh(cache)
        later = IDLE + 10
        chosen = reports.choose(cache, False, later)
        self.assertEqual(chosen[0]["sessions"][0]["status"], "stale")
        self.assertEqual(reports.attention_items(chosen, later)[0]["kind"], "stale")
        f = self.store.read("X")
        self.assertEqual(f.events[2]["session"], "design")
        self.assertEqual(reports.snapshot(f, "sessions", later, {})["sessions"][0]["status"], "stale")

    def test_newer_schema(self):
        path = self.folder / "newer.db"
        db = sqlite3.connect(path)
        db.execute("PRAGMA user_version=999")
        db.close()
        with self.assertRaisesRegex(Error, "newer version"):
            Store(path)

    def test_hook_replay_and_post_commit(self):
        self.send(1, "add", name="first", milestone="group")
        file = self.folder / "events.txt"
        argv = [
            sys.executable,
            "-c",
            "import sys;open(sys.argv[1],'a').write(sys.stdin.read());sys.exit(int(sys.argv[2]))",
            str(file),
        ]
        with self.assertRaises(Error):
            dispatch(self.store, argv + ["1"], name="demo", kind=["add"])
        dispatch(self.store, argv + ["0"], name="demo", kind=["add"])
        dispatch(self.store, argv + ["0"], name="demo", kind=["add"])
        entries = [json.loads(line) for line in file.read_text().splitlines()]
        self.assertEqual([e["seq"] for e in entries], [2, 3, 2, 3])
        self.assertEqual(entries[0]["id"], entries[2]["id"])
        with self.assertRaisesRegex(Error, "filters"):
            dispatch(self.store, argv + ["0"], name="demo", kind=["done"])
        with patch.dict(os.environ, DAILIES_DB=str(self.db)):
            dispatch(
                self.store,
                [sys.executable, "-B", "-m", "dailies", "note", "X", "plugin"],
                name="write-back",
            )
        self.assertEqual(self.store.latest_sequence(), 4)

    def test_publish_escapes_and_preserves_existing_file(self):
        output = self.folder / "Status.html"
        custom = self.folder / "custom.html"
        custom.write_text("<h1>$title</h1>")
        with redirect_stdout(io.StringIO()):
            publish(self.store, "X", output, custom)
        self.assertEqual(output.read_text(), "<h1>A &lt; B &amp; C</h1>")
        custom.write_text("$unknown")
        with self.assertRaises(Error):
            publish(self.store, "X", output, custom)
        self.assertEqual(output.read_text(), "<h1>A &lt; B &amp; C</h1>")

    def test_watch_changes_and_interval(self):
        target = self.folder / "Watch.md"
        cmd = [
            sys.executable,
            "-B",
            "-m",
            "dailies",
            "publish",
            "X",
            "--output",
            str(target),
            "--watch",
            "--interval",
            "1",
        ]
        proc = subprocess.Popen(
            cmd, env={**os.environ, "DAILIES_DB": str(self.db)}, stdout=subprocess.DEVNULL
        )

        def until(condition):
            stop = time.monotonic() + 5
            while not condition() and time.monotonic() < stop:
                time.sleep(0.05)
            self.assertTrue(condition())

        try:
            until(target.exists)
            self.send(2, "add", name="New task")
            until(lambda: "New task" in target.read_text())
            stamp = target.stat().st_mtime_ns
            until(lambda: target.stat().st_mtime_ns > stamp)
        finally:
            proc.terminate()
            proc.wait(timeout=5)

    def test_gate_requires_matching_commit(self):
        rules = policy.select(CONFIG, "web")
        self.store.write("W", "plan", "Codex", now=0, profile=rules, title="Review")

        def write(t, kind, **data):
            return self.store.write("W", kind, "Codex", now=t, user="Riley", **data)

        write(1, "stage", name="build")
        ref = "a/b#1"
        sha = "a" * 40
        write(2, "pr", ref=ref, head=sha)
        for i, (key, source) in enumerate(
            [("tests", "ci"), ("accessibility", "human"), ("code-review", "ai")]
        ):
            write(
                i + 3,
                "review",
                ref=ref,
                head=sha,
                check=key,
                source=source,
                detail="example",
                outcome="pass",
            )
        with self.assertRaises(Error):
            write(6, "stage", name="review")
        write(
            7,
            "review",
            ref=ref,
            head=sha,
            check="code-review",
            source="human",
            detail="reviewed",
            outcome="pass",
        )
        self.assertEqual(self.store.read("W").counts(), (0, 0))
        write(8, "stage", name="review")
        write(9, "pr", ref=ref, head="b" * 40)
        with self.assertRaises(Error):
            write(10, "stage", name="release")
        with self.assertRaises(Error):
            write(
                11, "review", ref=ref, head=sha, check="tests", source="ci", detail="late", outcome="pass"
            )

    def test_changes_block_review_and_later_activity_surfaces_after_delivery(self):
        rules = policy.select(CONFIG, "web")
        ref = "org/app#17"
        sha = "a" * 40

        def write(kind, **data):
            self.store.write("W", kind, "Riley", **data)

        def status():
            rows = {}
            self.store.refresh(rows)
            return rows["W"], reports.attention_items([rows["W"]], time.time())

        write("plan", profile=rules, title="Review")
        write("stage", name="build")
        write("pr", ref=ref, head=sha)
        for check, rule in rules["review"]["checks"].items():
            write(
                "review",
                ref=ref,
                head=sha,
                check=check,
                source=rule["source"],
                detail="evidence",
                outcome="pass",
            )
        write("pr", ref=ref, status="changes")
        row, items = status()
        self.assertFalse(row["gate"]["passed"])
        self.assertTrue(row["gate"]["prs"][0]["blocked_by_changes"])
        self.assertEqual(row["gate"]["prs"][0]["score"], 100)
        with self.assertRaisesRegex(Error, "checks outstanding"):
            write("stage", name="review")
        # A cached pre-upgrade summary should give the same answer.
        row["gate"].pop("block_changes")
        row["gate"]["prs"][0].pop("blocked_by_changes")
        row["gate"]["passed"] = True
        with self.store.db:
            self.store.db.execute("UPDATE summaries SET body=? WHERE feature='W'", (json.dumps(row),))
        self.assertFalse(status()[0]["gate"]["passed"])
        write("pr", ref=ref, status="approved")
        write("stage", name="review")
        write("stage", name="release")
        self.assertEqual(status()[1], [])
        write("pr", ref=ref, status="changes")
        row, items = status()
        self.assertEqual(row["status"], "delivered")
        self.assertEqual(items[0]["kind"], "changes")
        self.assertIn(ref, items[0]["text"])
        write("pr", ref=ref, status="approved")
        self.assertEqual(status()[1], [])
        write("pr", ref=ref, head="b" * 40, status="review")
        row, items = status()
        self.assertEqual(row["status"], "delivered")
        self.assertFalse(row["gate"]["passed"])
        self.assertEqual(items[0]["kind"], "review")
        self.assertIn("b" * 12, items[0]["text"])
        write("pr", ref=ref, status="open")
        self.assertEqual(status()[1][0]["kind"], "checks")
        write("stage", name="review", reopen=True)
        self.assertNotEqual(status()[0]["status"], "delivered")

    def test_changes_policy_can_be_advisory(self):
        rules = policy.select(CONFIG, "web")
        checks = {
            k: {"outcome": "pass", "head": "a" * 40, "source": rule["source"]}
            for k, rule in rules["review"]["checks"].items()
        }
        prs = [dict(status="changes", ref="org/app#12", head="a" * 40, checks=checks)]
        rules["review"]["block_changes"] = False
        self.assertTrue(policy.evaluate(rules, prs)["passed"])
        checks["tests"]["head"] = "b" * 40
        self.assertFalse(policy.evaluate(rules, prs)["passed"])
        checks["tests"].update(head="a" * 40, source="ai")
        self.assertFalse(policy.evaluate(rules, prs)["passed"])
        profile = {k: rules[k] for k in ("revision", "stages", "review")}
        policy.validate(profile)
        profile["review"]["block_changes"] = "false"
        with self.assertRaises(policy.ConfigError):
            policy.validate(profile)

    def test_team_selection_and_config_validation(self):
        platform = policy.select(CONFIG, "platform")
        with self.assertRaises(policy.ConfigError):
            policy.select(CONFIG, None)
        self.store.write("P", "plan", "team", now=1, profile=platform, title="Import")
        self.assertEqual(self.store.read("P").flows["factory"].names, ["plan", "implement", "test"])
        platform["stages"].clear()
        self.assertEqual(self.store.read("P").profile["stages"][0], "design")
        for text in ["version: 1\nversion: 1\nteams: {}", "version: 1\nteams:\n  bad: {command: echo}"]:
            path = self.folder / "invalid.yaml"
            path.write_text(text)
            with self.assertRaises(policy.ConfigError):
                policy.profiles(path)
