"""Check PR history, local contributors and responsive terminal output."""

import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from dailies import dashboard, display
from dailies.demo import demo
from dailies.storage import Store
from dailies.tracker import Error


class TeamTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.send(0, "plan", title="Client update")
        self.send(1, "add", name="Write")

    def send(self, t, verb, user="Riley", **data):
        return self.store.write("X", verb, "Codex", now=t, user=user, **data)

    def test_shared_tool_and_handoff(self):
        self.send(2, "start", id=1)
        self.send(3, "begin", name="build", lane="build")
        self.send(4, "suspend", "Pat")
        self.send(5, "resume", "Pat")
        with self.assertRaises(Error):
            self.send(6, "done", "Pat", id=1)
        with self.assertRaises(Error):
            self.send(6, "end", "Pat", name="build", lane="build", outcome="ok")
        cache = {}
        rev = self.store.refresh(cache)
        self.assertEqual(display.choose(cache, True, 6, ["Pat"]), [])
        self.assertEqual(len(display.choose(cache, False, 6, ["Pat"])), 1)
        self.assertEqual(len(display.choose(cache, True, 6, ["Riley"])), 1)
        self.send(7, "end", name="build", lane="build", outcome="ok")
        self.send(8, "pause", id=1)
        self.send(9, "start", "Pat", id=1)
        self.store.refresh(cache, rev)
        self.assertEqual(display.choose(cache, True, 10, ["Riley"]), [])
        self.assertEqual(display.choose(cache, True, 10, ["Pat"])[0]["running"][0]["user"], "Pat")

    def test_review_windows_and_aliases(self):
        ref = "Org/Web#19"
        url = "https://github.com/org/Web/pull/19/files"
        self.send(2, "pr", ref=ref, title="Publish", author="Chris", tasks=[1, 1])
        self.send(3, "pr", ref=url, status="review")
        self.send(4, "pr", ref=ref, status="review")
        self.send(6, "pr", ref=ref, status="changes")
        self.send(8, "pr", ref=ref, status="review")
        self.send(9, "pr", ref="org/api#19", status="closed")
        rows = [display.overview(self.store.read("X"), 10)]
        current = display.pulls(rows, 10, True)
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0]["review_seconds"], 5)
        self.send(12, "pr", ref=ref, status="approved")
        self.send(13, "suspend")
        self.send(14, "pr", "Pat", ref=ref, status="merged")
        self.send(15, "pr", ref=ref, detail="Follow up")
        with self.assertRaises(Error):
            self.send(16, "pr", ref=ref, status="open")
        with self.assertRaises(Error):
            self.send(16, "pr", ref="org/api#19", tasks=[99])
        feature = self.store.read("X")
        self.assertEqual(feature.counts(), (0, 1))
        rows = [display.overview(feature, 18)]
        self.assertEqual(display.pulls(rows, 18, True), [])
        prs = display.pulls(rows, 18)
        self.assertEqual(len(prs), 2)
        pr = prs[0]
        self.assertEqual(
            pr["transitions"],
            [[3, "review"], [6, "changes"], [8, "review"], [12, "approved"], [14, "merged"]],
        )
        for field, value in {
            "merged_at": 14,
            "review_seconds": 7,
            "status": "merged",
            "ref": url,
            "tasks": [1],
            "title": "Publish",
            "author": "Chris",
        }.items():
            self.assertEqual(pr[field], value, field)

    def test_legacy_upgrade_preserves_events(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.db"
            store = Store(path)
            with store.db:
                raw = []
                for e in self.store.read("X").events:
                    del e["user"]
                    raw.append(json.dumps(e))
                    store.db.execute("INSERT INTO events(feature,event) VALUES('X',?)", (raw[-1],))
                store.db.execute("INSERT INTO summaries VALUES('X','Personal',2,'{}','[]')")
                store.db.execute("PRAGMA user_version=1")
            store.db.close()
            migrated = Store(path)
            try:
                cache = {}
                migrated.refresh(cache)
                self.assertEqual(cache["X"]["total"], 1)
                self.assertEqual(cache["X"]["users"], [])
                self.assertEqual(cache["X"]["prs"], [])
                self.assertEqual(
                    [r[0] for r in migrated.db.execute("SELECT event FROM events ORDER BY seq")], raw
                )
                self.assertEqual(migrated.db.execute("PRAGMA user_version").fetchone()[0], 6)
            finally:
                migrated.db.close()

    def test_views_fit(self):
        t = datetime(2026, 12, 11, 15).timestamp()
        self.store.clock = lambda: t
        key = demo(self.store)
        f = self.store.read(key)
        f.title = "推送版本 • " + "长" * 150
        rows = [display.overview(f, t)]
        for plain in (True, False):
            with patch.dict(os.environ):
                if plain:
                    os.environ["NO_COLOR"] = "1"
                else:
                    os.environ.pop("NO_COLOR", None)
                for w, h in [(45, 16), (79, 24), (110, 31), (140, 36)]:
                    for mode in [
                        "board",
                        "show",
                        "activity",
                        "today",
                        "timeline",
                        "prs",
                        "attention",
                        "delivery",
                        "sessions",
                    ]:
                        d = display.snapshot(f, mode, t, {}) if mode not in ("board", "prs") else None
                        lines, _, _ = dashboard.screen(
                            rows, key if mode != "board" else None, d, mode, t, w, h
                        )
                        self.assertEqual(len(lines), h)
                        self.assertTrue(all(dashboard.width(line) == w for line in lines), (mode, w))
                        self.assertEqual(any("\033" in line for line in lines), not plain)
                        if mode == "today" and w >= 110:
                            self.assertIn("Publish reviewed text", "".join(lines))
                        if mode == "show" and w >= 110:
                            for text in ["BURNDOWN", "demo/api#91", "Riley / Codex", "60%"]:
                                self.assertIn(text, "".join(lines))
                empty, _, _ = dashboard.screen([], None, None, "show", t, 80, 24)
                self.assertIn("dailies plan", "".join(empty))
