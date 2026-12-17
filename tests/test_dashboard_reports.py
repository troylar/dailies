"""Single snapshot dashboard reports."""

import io
import json
import os
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, dashboards, sharing, web
from dailies import dashboard_reports as reports
from dailies.storage import Store
from dailies.tracker import Error


class DashboardReports(unittest.TestCase):
    def setUp(self):
        self.doc = dict(
            version=1,
            title="Private board",
            widgets=["progress", "issues", "states", "requests"],
            order="priority",
            scope={"projects": ["Personal"]},
        )
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=str(self.path.parent),
                DAILIES_DB=str(self.path),
                DAILIES_SESSION="",
                DAILIES_USER="Sam",
            )
        )

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(list(args))
        return out.getvalue()

    def seed(self):
        store = Store(self.path, clock=lambda: 10000)
        self.addCleanup(store.db.close)
        store.write("A", "plan", "Sam", now=1, title="Review <example>")
        for i, duration in enumerate((10, 20, 30, 40, 0), 1):
            start = i * 100
            store.write("A", "add", "Sam", now=start, name=f"Work {i}")
            if duration:
                store.write("A", "start", "Sam", now=start, id=i)
            store.write("A", "done", "Sam", now=start + duration, id=i)
        store.write("A", "note", "Sam", detail="Private evidence")
        store.write("A", "add", "Sam", name="Approval")
        store.write("A", "wait", "Sam", id=6, on="Sam", detail="Private reason")
        dashboards.change(store.db, "Sam", 10000, dict(op="save", id="team", base=0, definition=self.doc))
        return store

    def test_capture(self):
        store = self.seed()

        def capture():
            return reports.capture(store, "Sam", "team", 1)[1]

        r = capture()
        self.assertEqual(r["totals"], r["widgets"][0]["value"])
        self.assertEqual(r["totals"]["without_stages"], r["totals"]["issues"])
        self.assertEqual(
            r["timing"],
            dict(timed=4, missing=1, omitted_issues=0, median_seconds=25, predictions=1, mae_seconds=20),
        )
        store.write("B", "plan", "Sam", title="Hidden", project="Elsewhere")
        self.assertEqual(r, capture())
        store.write("A", "add", "Sam", name="Late edit")
        self.assertEqual(r["totals"]["total"], 6)
        self.assertEqual(capture()["totals"]["total"], 7)
        for web_format in (True, False):
            text = reports.render(r, web_format)
            self.assertEqual(text, reports.render(r, web_format))
            self.assertNotIn("<example>", text)
            self.assertIn(r["capture_id"], text)
            self.assertIn("Approval", text)
            self.assertNotIn("Private evidence", text)
            self.assertNotIn("Private reason", text)
            self.assertNotIn("Hidden", text)
        with patch.object(reports, "MAX_EVENTS", 1):
            self.assertEqual(capture()["timing"]["omitted_issues"], 1)
            self.assertIn("Insufficient data", reports.render(capture(), True))
        self.assertEqual(list(reports.backtest([(0, 4, 4), (1, 3, 2), (1, 5, 4), (4, 6, 2)])), [])

    def test_output(self):
        self.seed()
        root = self.path.parent / "output"
        cmd = ["report", "team", "--revision", "1", "--output", str(root)]
        info = json.loads(self.command(*cmd, "--json"))
        self.assertEqual({p.name for p in root.iterdir()}, {"report.md", "report.html"})
        for p in root.iterdir():
            self.assertIn(info["capture_id"], p.read_text())
        with self.assertRaises(Error):
            self.command(*cmd)
        preview = web.view(self.path, "view=insights&id=team&revision=1", None, False)[2]
        self.assertEqual(info["timing"], preview["timing"])
        self.assertNotIn("widgets", preview)
        with self.assertRaises(Error):
            web.view(self.path, "view=insights&id=team&revision=1", None, True)

    def test_race(self):
        store = self.seed()
        folder = self.path.parent / "race"
        render = reports.render

        def pause(report, web):
            if web:
                other = Store(self.path)
                with closing(other.db), other.db:
                    sharing.pause(other, "incident", "Sam")
            return render(report, web)

        with (
            patch.object(reports, "render", side_effect=pause),
            self.assertRaisesRegex(Error, "Publication paused"),
        ):
            reports.export(store, "Sam", "team", 1, folder)
        self.assertFalse(folder.exists())

    def test_all_pages(self):
        store = self.seed()
        for i in range(28):
            store.write(f"K{i}", "plan", "Sam", title=f"Example number {i}")
        report = reports.capture(store, "Sam", "team", 1)[1]
        self.assertEqual(len(report["widgets"][1]["value"]["items"]), 29)
        self.assertNotIn("Private reason", reports.render(report, False))
        missing = dict(self.doc, scope={"issues": ["missing"]})
        dashboards.change(store.db, "Sam", 1, dict(op="save", id="empty", base=0, definition=missing))
        with self.assertRaises(Error):
            reports.capture(store, "Sam", "empty", 1)

    def test_snapshot_during_write(self):
        store = self.seed()
        store.db.execute("PRAGMA journal_mode=WAL")
        other = Store(self.path)
        self.addCleanup(other.db.close)
        timing = reports.timing

        def finish(*args):
            other.write("A", "done", "Sam", id=6, now=10001)
            return timing(*args)

        with patch.object(reports, "timing", side_effect=finish):
            snapshot = reports.capture(store, "Sam", "team", 1)[1]
        self.assertEqual(snapshot["totals"]["done"], 5)
        self.assertEqual(snapshot["timing"]["missing"], 1)
        self.assertEqual(reports.capture(store, "Sam", "team", 1)[1]["totals"]["done"], 6)
