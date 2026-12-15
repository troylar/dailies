import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from dailies import __version__, cli
from dailies.demo import demo
from dailies.reports import choose, daily, snapshot
from dailies.storage import Store
from dailies.tracker import IDLE, Error, Feature, flow_eta, historical, task_eta


class FirstRunTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.db = Path(work.name) / "practice #1.db"
        env = patch.dict(os.environ, DAILIES_DB=str(self.db), DAILIES_TEAM="", DAILIES_CONFIG="")
        env.start()
        self.addCleanup(env.stop)

    def command(self, *args, interactive=True):
        out = io.StringIO()
        with redirect_stdout(out), patch.object(out, "isatty", return_value=interactive):
            try:
                cli.main(args)
            except SystemExit as exc:
                self.assertEqual(exc.code, 0)
        return out.getvalue()

    def test_discovery_does_not_create_or_migrate_storage(self):
        self.assertIn("Start here", self.command("--help"))
        self.assertIn("dailies add", self.command("--help"))
        self.assertIn("dailies add", self.command("add", "--help"))
        self.assertIn(__version__, self.command("--version"))
        self.assertIn(
            f'version = "{__version__}"',
            (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(),
        )
        self.assertIn("No database yet", self.command("info"))
        self.assertFalse(self.db.exists())
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("PRAGMA user_version=3")
            data = json.loads(self.command("info", "--json"))
            self.assertEqual(data["database"], str(self.db.resolve()))
            self.assertEqual(data["schema"], 3)
            self.assertIn("Back up", self.command("info"))
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0], 0)

    def test_guidance_uses_real_keys_and_ids(self):
        self.assertIn("dailies plan", self.command())
        self.assertIn("dailies add APP-42", self.command("plan", "APP-42", "Invite"))
        self.assertIn("dailies add APP-42", self.command("show", "APP-42"))
        text = self.command("add", "APP-42", "Write", "--group", "Email")
        self.assertIn("Group #1", text)
        self.assertIn("Task #2", text)
        self.assertIn("dailies start APP-42 2", text)
        with self.assertRaisesRegex(Error, "dailies start APP-42 2"):
            self.command("start", "APP-42", "1")
        self.assertIn("dailies watch APP-42", self.command("start", "APP-42", "2"))
        self.assertIn("dailies today APP-42", self.command("done", "APP-42", "2"))

    def test_legacy_alias_and_pipes(self):
        self.command("plan", "A", "New")
        text = self.command("add", "A", "First", "--milestone", "Pilot", interactive=False)
        self.assertIn("add #2 First", text)
        self.assertNotIn("Next", text)
        second = json.loads(self.command("add", "A", "Second", "--group", "Pilot", "--json"))
        self.assertEqual((second["parent"], second["id"]), (1, 3))


class TrackerTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.send(0, "plan", title="Publish update", project="P", refs=["GH#52", "ABC-123"])

    def send(self, t, action, actor="a", **kw):
        return self.store.write("work", action, actor, now=t, **kw)

    @property
    def f(self):
        return self.store.read("work")

    def test_tree(self):
        self.send(1, "add", name="door", milestone="House")
        self.send(2, "add", name="window", milestone="House")
        self.send(3, "add", name="hinge", parent=2)
        self.send(4, "add", name="paint", parent=2)
        self.send(5, "done", id=5)
        self.assertEqual((1, 3), self.f.counts())
        snap = snapshot(self.f, "show", 7, {})
        self.assertEqual([(1, 3), (1, 2)], [(x["done"], x["total"]) for x in snap["tasks"][:2]])
        with self.assertRaises(Error):
            self.send(6, "done", id=2)
        with self.assertRaises(Error):
            self.send(7, "add", parent=0, name="invalid root")
        self.send(8, "drop", id=3, detail="No window")
        self.assertEqual((1, 2), self.f.counts())
        self.send(9, "reopen", id=3)
        self.send(10, "reopen", id=5)
        self.assertEqual((0, 3), self.f.counts())
        self.assertEqual(self.f.original, {3, 4, 5})

    def test_deep(self):
        f = Feature(self.f.events)
        for i in range(1, 1250):
            f.apply({"at": i, "kind": "add", "name": str(i), "parent": i - 1, "id": i, "test": False})
        self.assertEqual(snapshot(f, "show", 1300, {})["tasks"][0]["total"], 1)

    def test_claim_and_conflict(self):
        self.send(1, "add", name="a")
        self.send(2, "start", id=1)
        with self.assertRaises(Error):
            self.send(3, "done", actor="b", id=1)
        self.assertEqual(len(self.f.events), 3)
        self.send(4, "pause", id=1)
        self.send(8, "start", id=1, actor="b")
        self.send(11, "done", id=1, actor="b")
        self.assertEqual(self.f.times(11)["active"], 5)

    def test_tests(self):
        self.send(1, "add", name="tests", test=True)
        self.send(2, "result", id=1, outcome="fail", detail="3 failed")
        with self.assertRaises(Error):
            self.send(3, "done", id=1)
        self.assertEqual(self.f.counts(), (0, 1))
        self.send(5, "result", id=1, outcome="pass")
        self.assertEqual(self.f.counts(), (1, 1))
        self.assertEqual([e["outcome"] for e in self.f.events if e["kind"] == "result"], ["fail", "pass"])

    def test_activity_parallel(self):
        self.send(1, "flow", lane="ci", names=["unit", "lint"])
        self.send(2, "begin", lane="ci", name="unit")
        self.send(3, "begin", actor="two", lane="docs", name="proof")
        with self.assertRaises(Error):
            self.send(4, "begin", actor="two", lane="ci", name="unit")
        self.send(5, "end", lane="ci", name="unit", outcome="failed")
        self.send(6, "begin", lane="ci", name="unit")
        self.send(8, "end", lane="ci", name="unit", outcome="ok")
        self.send(9, "end", actor="two", lane="docs", name="proof", outcome="ok")
        self.assertEqual(self.f.times(10)["active"], 7)
        self.assertEqual(historical([self.f])["ci", "unit"], [5])
        self.assertEqual(self.f.counts(), (0, 0))
        self.send(10, "begin", lane="ci", name="extra")
        self.assertEqual(self.f.events[1]["names"], ["unit", "lint"])
        self.assertEqual(self.f.flows["ci"].names, ["unit", "lint", "extra"])

    def test_pause_freezes(self):
        self.send(1, "add", name="a")
        self.send(2, "add", name="b")
        self.send(3, "wait", id=2, detail="signoff")
        self.send(4, "start", id=1)
        self.send(5, "begin", lane="ci", name="build", tasks=[1, 2])
        self.send(10, "suspend")
        self.assertEqual(self.f.flows["ci"].open(30)["seconds"], 5)
        self.assertEqual(self.f.times(40)["waiting"], 7)
        with self.assertRaises(Error):
            self.send(41, "done", id=1)
        self.send(100, "resume")
        self.send(105, "end", lane="ci", name="build", outcome="ok")
        self.send(106, "done", id=1)
        self.assertEqual(
            self.f.times(106), {"active": 12, "workflow": 10, "paused": 90, "waiting": 13, "elapsed": 106}
        )
        self.assertEqual(self.f.flows["ci"].attempts[0]["seconds"], 10)

    def test_stale(self):
        self.send(1, "add", name="stale")
        self.send(2, "start", id=1)
        self.send(3, "begin", lane="factory", name="plan")
        self.assertEqual(snapshot(self.f, "show", IDLE + 4, {})["status"], "stale")
        self.assertEqual(self.f.times(IDLE * 3)["active"], IDLE + 1)
        self.send(IDLE + 10, "start", actor="second", id=1)

    def test_estimates(self):
        self.assertEqual(task_eta(self.f, 1), ("No tasks", None))
        for i in range(1, 5):
            self.send(i, "add", name=str(i))
        for i in range(1, 4):
            self.send(10 * i, "start", id=i)
            self.send(10 * i + i, "done", id=i)
        self.assertEqual(task_eta(self.f, 34)[1], [1, 2, 3])
        self.send(35, "start", id=4)
        self.assertEqual(task_eta(self.f, 36)[1], [0, 1, 2])
        self.send(37, "wait", id=4, detail="review")
        self.assertEqual(task_eta(self.f, 38), ("On hold", None))

    def test_learning(self):
        self.send(1, "flow", lane="f", names=["plan", "test"])
        self.send(2, "begin", lane="f", name="plan")
        f = self.f.flows["f"]
        hist = {("f", "plan"): [10, 20, 30], ("f", "test"): [2, 3, 4]}
        self.assertEqual(flow_eta(f, "f", 5, hist)[1], [9, 20, 31])
        self.assertIsNone(flow_eta(f, "f", 5, {})[1])
        self.assertIsNone(flow_eta(f, "f", 35, hist)[1])

    def test_midnight(self):
        day = datetime.now().date()
        midnight = datetime.combine(day, datetime.min.time()).timestamp()
        self.send(midnight - 65, "add", name="x")
        self.send(midnight - 60, "start", id=1)
        self.send(midnight + 20, "add", name="y")
        self.send(midnight + 30, "done", id=1)
        d = daily(self.f, midnight + 100, day)
        self.assertEqual((d["opening"], d["remaining"], d["added"], d["times"]["active"]), (1, 1, [2], 30))
        prev = daily(self.f, midnight + 100, day - timedelta(days=1))
        self.assertEqual((prev["remaining"], prev["times"]["active"]), (1, 60))

    def test_sample(self):
        key = demo(self.store)
        f = self.store.read(key)
        self.assertEqual(f.counts(), (6, 10))
        self.assertEqual(len(f.original), 9)
        cache = {}
        self.store.refresh(cache, projects=["Dailies"])
        self.assertEqual([r["key"] for r in choose(cache, True, f.events[-1]["at"])], [key])
        mismatch = {}
        self.store.refresh(mismatch, projects=["P"], keys=[key])
        self.assertEqual(mismatch, {})

    def test_incremental_projection(self):
        cache = {}
        seq = self.store.refresh(cache)
        self.send(1, "begin", lane="review", name="read")
        after = self.store.refresh(cache, seq)
        self.assertGreater(after, seq)
        self.assertEqual(choose(cache, True, 14)[0]["steps"][0]["seconds"], 13)
        self.assertEqual(choose(cache, True, IDLE + 9), [])
        self.send(15, "suspend")
        self.store.refresh(cache, after)
        self.assertEqual(choose(cache, False, 555)[0]["steps"][0]["seconds"], 14)
        self.assertEqual(choose(cache, False, 555)[0]["status"], "paused")


class LocalTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = str(Path(self.directory.name) / "dailies.db")
        self.call("plan", "X", "Example", "--project", "Demo")

    def call(self, *args, code=0):
        r = subprocess.run(
            [sys.executable, "-B", "-m", "dailies", *args],
            env={**os.environ, "DAILIES_DB": self.path},
            check=False,
            capture_output=True,
            text=True,
            timeout=8,
        )
        self.assertEqual(r.returncode, code, r.stderr)
        return r.stdout

    def test_users_and_pull_requests(self):
        self.call("add", "X", "first", "--user", "Riley")
        self.call(
            "time", "X", "tests", "--user", "Riley", "--agent", "Codex", "--", sys.executable, "-c", "pass"
        )
        self.call("pr", "X", "org/ui#1", "draft", "--user", "Sam", "--task", "1", "--author", "Pat")
        self.call("pr", "X", "org/ui#1", "review", "--user", "Sam", "--note", "Review requested")
        self.assertEqual(json.loads(self.call("users", "--json"))["Riley"], ["X"])
        items = json.loads(self.call("prs", "X", "--user", "Sam", "--open", "--json"))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["author"], "Pat")
        self.assertEqual(items[0]["tasks"], [1])
        self.assertEqual(json.loads(self.call("prs", "--project", "Other", "--json")), [])
        self.assertEqual(json.loads(self.call("show", "X", "--json"))["prs"][0]["status"], "review")
        self.assertIn("Review requested", self.call("timeline", "X", "--user", "Sam"))
        events = json.loads(self.call("timeline", "X", "--user", "Riley", "--json"))["events"]
        self.assertEqual(
            [e["kind"] for e in events if e["actor"] == "Codex" and e["kind"] in ("begin", "end")],
            ["begin", "end"],
        )
        self.assertTrue(all(e["user"] == "Riley" for e in events))

    def test_race(self):
        self.call("add", "X", "a")
        barrier = Barrier(2)

        def run(actor):
            s = Store(self.path)
            with closing(s.db):
                barrier.wait(timeout=3)
                try:
                    s.write("X", "start", actor, id=1)
                except Error:
                    return False
                return True

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(run, ["a", "b"])), 1)

    def test_wrapper_and_filter(self):
        self.call("time", "X", "unit", "--", sys.executable, "-c", "raise SystemExit(7)", code=7)
        out = self.call("time", "X", "unit", "--", sys.executable, "-c", 'print("output")')
        self.assertEqual("output", out.strip())
        stats = json.loads(self.call("activity", "X", "--json"))
        self.assertEqual([a["exit"] for a in stats["flows"][0]["attempts"]], [7, 0])
        self.assertNotIn("output", self.call("timeline", "X"))
        self.assertIn("Example", self.call("watch", "--project", "Demo", "--once"))
        self.assertNotIn("Example", self.call("watch", "--project", "Else", "--once"))

    def test_project_history(self):
        store = Store(self.path)
        self.addCleanup(store.db.close)
        for key, elapsed in [("p1", 20), ("p2", 30), ("p3", 40), ("other", 900)]:
            store.write(
                key, "plan", "tester", now=0, project="Other" if key == "other" else "Demo", title=key
            )
            store.write(key, "begin", "tester", now=1, lane="factory", name="plan")
            store.write(key, "end", "tester", now=elapsed + 1, lane="factory", name="plan", outcome="ok")
        self.call("flow", "X", "plan", "--lane", "factory")
        f = json.loads(self.call("activity", "X", "--json"))["flows"][0]
        self.assertEqual(f["steps"][0]["samples"], 3)
        self.assertEqual(f["eta"], [20, 30, 40])

    def test_readiness(self):
        self.call("add", "X", "one")
        self.call("add", "X", "one", code=1)
        self.call("note", "X", "status")
        self.call("plan", "Y", "Another")
        self.call("pause", "X")
        self.call("start", "Y", "1", code=1)
        self.assertEqual(len(json.loads(self.call("list", "--json"))), 2)
        self.assertIn("PAUSED", self.call("show", "X"))
        self.call("resume", "X")
        self.assertIn("READY", self.call("show", "X"))


if __name__ == "__main__":
    unittest.main()
