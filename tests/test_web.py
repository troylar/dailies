"""Exercise the installed dashboard protocol with a real CLI writer and temporary SQLite data."""

import io
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from contextlib import closing, redirect_stdout
from datetime import datetime
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from dailies import cli, seen, settings, web
from dailies.milestones import Project
from dailies.storage import Store
from dailies.tracker import Error


class WebTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "work #1.db"

    def test_demo_keeps_advice_separate_from_required_review(self):
        writer = Store(self.path)
        with closing(writer.db):
            web.review_demo(writer)
        result = web.view(self.path, "key=UI-92", None, True)[2]["issue"]
        self.assertEqual(result["done"], result["total"])
        self.assertFalse(result["gate"]["passed"])
        review = result["gate"]["prs"][0]
        self.assertEqual(review["score"], 90)
        self.assertIn("accessibility", review["advice"])
        self.assertEqual(review["checks"][-1]["status"], "pending")

    def test_demo_keeps_attempts_visible_while_real_work_ages(self):
        started = 1797253200
        writer = Store(self.path, clock=lambda: started)
        with closing(writer.db):
            web.milestone_demo(writer)
            web.seed_demo(writer)
            web.activity_demo(writer)

        def attempts(demo):
            view = web.view(self.path, "view=activity&hours=1", None, demo, sample_time=started)
            return [
                a
                for lane in view[2]["activity"]["lanes"]
                if lane["issue"] == "API-24" and lane["lane"] != "Task waits"
                for a in lane["attempts"]
            ]

        with patch("dailies.web.time.time", return_value=started + 7200):
            self.assertEqual([a["attempt"] for a in attempts(True)], [1, 2])
            self.assertEqual(attempts(False), [])
            issue = web.view(self.path, "key=GH-52", None, True, sample_time=started)[2]["issue"]
            self.assertEqual(issue["status"], "active")
            self.assertEqual(issue["at"], started)

    def test_status_filter_checks_silent_workflow_steps(self):
        store = Store(self.path)
        with closing(store.db):
            store.write("S", "plan", "Sam", title="Prepare")
            store.write("S", "begin", "Sam", name="check", lane="build")

            def visible(status):
                return web.view(self.path, "status=" + status, None, False)[2]["count"]

            self.assertEqual(visible("in-progress"), 1)
            with patch.object(web.time, "time", return_value=store.clock() + 86400):
                self.assertEqual(visible("stale"), 1)
                self.assertEqual(visible("in-progress"), 0)

    def test_delivery_filters_intersect_status_before_paging(self):
        store = Store(self.path)
        with closing(store.db), patch.dict(os.environ, DAILIES_DB=str(self.path)):
            for key in ("A", "B", "C", "D"):
                store.write(
                    key, "plan", "Sam", title="Send receipt", project="Portal" if key != "B" else "Checkout"
                )
                store.write(key, "add", "Sam", name="Review")
                if key in ("C", "D"):
                    store.write(key, "stages", "Sam", names=["ship"])
                if key != "B":
                    store.write(key, "done", "Sam", id=1)
            store.write("D", "stage", "Sam", name="ship")

            def read(query):
                return web.view(self.path, query, None, False)[2]

            for delivery, status, expected in [
                ("unknown", None, {"A", "B"}),
                ("pending", None, {"C"}),
                ("delivered", None, {"D"}),
                ("unknown", "tasks-done", {"A"}),
                ("pending", "done", set()),
                ("delivered", "open", set()),
            ]:
                args = ["list", "--delivery", delivery, "--json"]
                query = "delivery=" + delivery
                if status:
                    args.extend(["--status", status])
                    query += "&status=" + status
                with redirect_stdout(io.StringIO()) as out:
                    cli.main(args)
                self.assertEqual({row["key"] for row in json.loads(out.getvalue())}, expected)
                self.assertEqual({row["key"] for row in read(query)["rows"]}, expected)
            with patch.object(web, "PAGE_SIZE", 1):
                result = read("delivery=unknown&page=1&key=D&sort=oldest")
                self.assertEqual((result["count"], result["page"], result["issue"]["key"]), (2, 1, "B"))
                self.assertEqual(read("delivery=unknown&project=Portal&q=receipt")["count"], 1)
                store.write("A", "stages", "Sam", names=["ship"])
                self.assertEqual(read("delivery=unknown&page=1&key=A")["page"], 0)
            with self.assertRaisesRegex(Error, "Unknown delivery"):
                read("delivery=other")

    def test_status_filter_before_paging_and_live_expiry(self):
        store = Store(self.path)
        with closing(store.db), patch.object(web, "PAGE_SIZE", 1):
            for key in ("A", "B", "C", "D"):
                store.write(
                    key, "plan", "Sam", title="Account " + key, project="Design" if key != "D" else "Other"
                )
                store.write(key, "add", "Sam", name="Review")
            store.write("A", "done", "Sam", id=1)
            store.write("B", "stages", "Sam", names=["release"])
            store.write("B", "done", "Sam", id=1)
            store.write("C", "start", "Sam", id=1)

            def read(query):
                return web.view(self.path, query, None, False)[2]

            self.assertEqual(read("status=done")["count"], 0)
            self.assertEqual(read("status=tasks-done")["issue"]["key"], "A")
            self.assertEqual(read("status=in-progress")["count"], 2)
            self.assertEqual(read("status=in-progress&key=D")["issue"]["key"], "C")
            self.assertEqual(read("status=in-progress&key=B")["issue"]["key"], "B")
            self.assertEqual(read("status=active,ready&project=Design&q=Account")["count"], 1)
            self.assertEqual(read("status=open&sort=oldest&page=2")["issue"]["key"], "B")
            with patch.object(web.time, "time", return_value=store.clock() + 86400):
                self.assertEqual(read("status=stale")["issue"]["key"], "C")
                self.assertEqual(read("status=active")["count"], 0)
            store.write("B", "stage", "Sam", name="release")
            self.assertEqual(read("status=in-progress&page=1&key=B")["page"], 0)
            self.assertEqual(read("status=done")["issue"]["key"], "B")
            self.assertEqual(read("status=open")["count"], 3)
            with self.assertRaisesRegex(Error, "Unknown issue status"):
                read("status=made-up")
            with patch.dict(os.environ, DAILIES_DB=str(self.path)), redirect_stdout(io.StringIO()) as out:
                cli.main(["list", "--status", "done", "--status", "tasks-done", "--json"])
                self.assertEqual({row["key"] for row in json.loads(out.getvalue())}, {"A", "B"})

    def test_sidebar_orders_all_projects_before_paging(self):
        writer = Store(self.path)
        with closing(writer.db), patch.object(web, "PAGE_SIZE", 2):
            for key, project, at in [
                ("A", "Zebra", 30),
                ("B", "Amber", 10),
                ("C", "Zebra", 20),
                ("D", "Amber", 20),
            ]:
                writer.write(key, "plan", "Sam", title="Issue " + key, project=project, now=at)

            def keys(query):
                return [r["key"] for r in web.view(self.path, query, None, False)[2]["rows"]]

            self.assertEqual(keys(""), ["A", "D"])
            self.assertEqual(keys("page=1"), ["C", "B"])
            self.assertEqual(keys("sort=oldest"), ["B", "C"])
            self.assertEqual(keys("sort=project"), ["D", "B"])
            self.assertEqual(keys("sort=project&page=1"), ["A", "C"])
            self.assertEqual(keys("sort=oldest&project=Zebra&q=Issue"), ["C", "A"])
            writer.write("B", "note", "Sam", detail="Update", now=40)
            self.assertEqual(keys(""), ["B", "A"])
            self.assertEqual(web.view(self.path, "key=C", None, False)[2]["issue"]["key"], "C")
            with self.assertRaisesRegex(Error, "Unknown issue order"):
                keys("sort=invalid")

    def set_priority(self, viewer, issue, value):
        root = settings.location(self.path, viewer)
        settings.change(root, settings.PRIORITY, value, issue=issue, route="Screen", actor=viewer)

    def test_personal_priorities_apply_before_filtering_and_paging(self):
        store = Store(self.path)
        with closing(store.db), patch.object(Path, "home", return_value=self.path.parent):
            for key, project, at in [("OLD", "Portal", 10), ("WORK", "Portal", 20), ("LATER", "Tools", 30)]:
                store.write(key, "plan", "Riley", title=key + " change", project=project, now=at)
            seq = store.latest_sequence()

            def sidebar(query="", tag=None):
                return web.view(self.path, query, tag, False)

            def keys(data):
                return [(row["key"], row["priority"]) for row in data["rows"]]

            with patch.dict(os.environ, DAILIES_USER="Riley"), patch.object(web, "PAGE_SIZE", 2):
                _, initial_tag, current = sidebar()
                self.assertEqual(keys(current), [("LATER", "normal"), ("WORK", "normal")])
                self.set_priority("Riley", "OLD", "pinned")
                self.set_priority("Riley", "LATER", "deprioritized")
                status, tag, current = sidebar(tag=initial_tag)
                self.assertEqual(status, 200)
                self.assertNotEqual(tag, initial_tag)
                self.assertEqual(keys(current), [("OLD", "pinned"), ("WORK", "normal")])
                self.assertEqual(current["issue"]["priority"], "pinned")
                self.assertEqual(keys(sidebar("page=1")[2]), [("LATER", "deprioritized")])
                self.assertEqual(
                    keys(sidebar("project=Tools&sort=project")[2]), [("LATER", "deprioritized")]
                )
                self.assertEqual(keys(sidebar("q=WORK")[2]), [("WORK", "normal")])
                self.assertEqual(keys(sidebar("sort=oldest")[2]), keys(current))
                self.assertEqual(store.latest_sequence(), seq)
                store.write("LATER", "add", "Riley", name="Review", now=40)
                store.write("LATER", "wait", "Riley", id=1, user="Riley", detail="Decide", on="me", now=41)
                self.assertEqual(keys(sidebar("mine=1&key=OLD")[2]), [("LATER", "deprioritized")])
                self.assertEqual(keys(sidebar()[2]), keys(current))
                with patch.dict(os.environ, DAILIES_USER="Someone else"):
                    self.assertEqual(keys(sidebar()[2]), [("LATER", "normal"), ("WORK", "normal")])
                self.set_priority("riley", "LATER", "normal")
                self.assertEqual(keys(sidebar()[2]), [("OLD", "pinned"), ("LATER", "normal")])

    def test_terminal_recency_matches_web_after_routine_updates(self):
        with (
            closing((store := Store(self.path)).db),
            patch.object(Path, "home", return_value=self.path.parent),
            patch.dict(os.environ, DAILIES_DB=str(self.path)),
            patch("dailies.storage.time.time", return_value=2000000),
        ):

            def run(*args):
                with redirect_stdout(io.StringIO()) as output:
                    cli.main(list(args))
                return output.getvalue()

            store.write("OLD", "plan", "Riley", title="Older issue", now=100)
            store.write("NEW", "plan", "Riley", title="Newer issue", now=100)
            store.write("TOP", "plan", "Riley", title="Latest work", now=200)
            run("note", "NEW", "No changes", "--check-in")
            run("describe", "OLD", "Context only")
            rows = json.loads(run("list", "--json"))
            web_rows = web.view(self.path, "key=OLD", None, False)[2]["rows"]
            self.assertEqual([row["key"] for row in web_rows], ["TOP", "NEW", "OLD"])
            self.assertEqual([row["key"] for row in rows], [row["key"] for row in web_rows])
            self.assertEqual(rows[-1]["updated"], 2000000)
            self.assertEqual(rows[-1]["change_at"], 100)
            for args in (("list",), ("watch", "--once")):
                text = run(*args)
                self.assertLess(text.index("Latest work"), text.index("Newer issue"))
                self.assertLess(text.index("Newer issue"), text.index("Older issue"))
                self.assertEqual(text.count(datetime.fromtimestamp(100).strftime("%b %d %H:%M")), 2)
            idle = json.loads(run("attention", "--json"))
            self.assertEqual({i["key"]: i["since"] for i in idle}, {"NEW": 100, "OLD": 100, "TOP": 200})
            run("note", "OLD", "Contract approved")
            self.assertEqual(json.loads(run("list", "--json"))[0]["key"], "OLD")
            self.assertNotIn("OLD", [i["key"] for i in json.loads(run("attention", "--json"))])

    def test_agent_check_ins_keep_old_work_in_place(self):
        store = Store(self.path)
        with closing(store.db), patch.object(Path, "home", return_value=self.path.parent):
            with patch.dict(os.environ, DAILIES_USER="Riley", DAILIES_DB=str(self.path)):
                store.write("OLD", "plan", "Riley", title="Old work", now=100)
                store.write("OLD", "note", "Riley", detail="Actual handoff", now=101)
                store.write("NEW", "plan", "Riley", title="New work", now=200)

                def data():
                    return web.view(self.path, "key=OLD", None, False)[2]

                seen.acknowledge(self.path, "Riley", {"key": "OLD", **data()["issue"]["catchup"]})
                with (
                    patch("dailies.storage.time.time", return_value=2000000),
                    redirect_stdout(io.StringIO()),
                ):
                    cli.main(["note", "OLD", "Reviewed. No change.", "--check-in"])
                    cli.main(["note", "OLD", "Rechecked. No change.", "--check-in"])
                    cli.main(["note", "NEW", "Reviewed. No change.", "--check-in"])
                result = data()
                self.assertEqual([row["key"] for row in result["rows"]], ["NEW", "OLD"])
                self.assertEqual(result["rows"][1]["updated"], 101)
                for view in ("portfolio", "briefing"):
                    self.assertEqual(
                        web.view(self.path, "view=" + view, None, False)[2]["rows"], result["rows"]
                    )
                self.assertFalse(result["rows"][1]["unread"])
                issue = result["issue"]
                self.assertEqual(issue["catchup"]["total"], 0)
                self.assertEqual(issue["events"][0]["label"], "Check-in")
                self.assertIn("Actual handoff", issue["pickup"]["highlights"][0]["text"])
                store.write("OLD", "add", "Riley", name="Actual new work", now=2000001)
                result = data()
                self.assertEqual(result["rows"][0]["key"], "OLD")
                self.assertTrue(result["rows"][0]["unread"])
                self.assertEqual(result["issue"]["catchup"]["total"], 1)

    def test_invalid_priority_file_keeps_work_available(self):
        store = Store(self.path)
        with closing(store.db), patch.object(Path, "home", return_value=self.path.parent):
            store.write("A", "plan", "Riley", title="Review")
            with patch.dict(os.environ, DAILIES_USER="Riley"):
                root = settings.location(self.path, "Riley")
                file = root.parents[1] / "priorities" / root.name / "issues.json"
                file.parent.mkdir(parents=True)
                file.write_text('{"A":"wrong"}')
                data = web.view(self.path, "", None, False)[2]
                self.assertFalse(data["priorityEnabled"])
                self.assertEqual(data["issue"]["key"], "A")

    def test_read_only_and_results(self):
        self.assertEqual(web.view(self.path, "", None, False)[2]["rows"], [])
        self.assertFalse(self.path.exists())
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA user_version=4")
        with self.assertRaisesRegex(Error, "dailies backup"):
            web.view(self.path, "", None, False)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 4)
        self.path = self.path.with_name("work.db")
        writer = Store(self.path)
        self.addCleanup(writer.db.close)
        web.milestone_demo(writer)
        web.seed_demo(writer)
        reader = Store(self.path, read_only=True)
        self.addCleanup(reader.db.close)
        with self.assertRaises(sqlite3.OperationalError):
            reader.db.execute("DELETE FROM events")
        data = web.view(self.path, "key=GH-52&history=6", None, True)[2]
        self.assertEqual(data["count"], 9)
        issue = data["issue"]
        self.assertEqual((issue["done"], issue["total"]), (6, 10))
        self.assertEqual(len(issue["events"]), 6)
        self.assertEqual(issue["stages"][2]["status"], "current")
        self.assertEqual(issue["flows"][0]["steps"][2]["status"], "running")
        self.assertNotIn("recent", issue)
        for query in ("q=app-312", "q=RILEY&project=Dailies", "project=Dailies&key=unknown"):
            result = web.view(self.path, query, None, False)[2]
            self.assertEqual([row["key"] for row in result["rows"]], ["GH-52"])
            self.assertEqual(result["issue"]["key"], "GH-52")
        with patch.object(web, "PAGE_SIZE", 2):
            page = web.view(self.path, "page=1&project=Portal", None, False)[2]
            self.assertEqual((page["count"], len(page["rows"])), (3, 1))
        self.assertEqual(web.view(self.path, "q=no-match", None, False)[2]["rows"], [])

    def test_recent_order_uses_substantive_revision_for_tied_pauses(self):
        store = Store(self.path)
        with closing(store.db):
            for key, project in (("A", "Shop"), ("B", "Shop"), ("C", "Other")):
                store.write(key, "plan", "Sam", title=key, project=project, now=100)
                store.write(key, "suspend", "Sam", now=200)
            store.write("A", "note", "Sam", detail="No change", check_in=True, now=300)
        cache = web.web_overview.DailyCache()
        with patch.object(web, "PAGE_SIZE", 1), patch.dict(os.environ, DAILIES_DB=str(self.path)):
            for scope, expected in (("", ["C", "B", "A"]), ("&project=Shop", ["B", "A"])):
                for mode in ("portfolio", "briefing"):
                    for page, key in enumerate(expected):
                        query = f"view={mode}{scope}&page={page}"
                        result = web.view(self.path, query, None, True, daily=cache, sample_time=400)
                        self.assertEqual(result, web.view(self.path, query, None, True, sample_time=400))
                        data = result[2]
                        self.assertEqual([row["key"] for row in data["rows"]], [key])
                        focus = data["overview" if mode == "portfolio" else mode]["focus"]
                        self.assertEqual([item["key"] for item in focus], expected)
                        if mode == "briefing":
                            changes = data["briefing"]["changes"]
                            self.assertEqual([item["key"] for item in changes], expected)
            with (
                redirect_stdout(io.StringIO()) as output,
                patch("dailies.storage.time.time", return_value=400),
            ):
                cli.main(["briefing", "--json"])
            report = json.loads(output.getvalue())
            for field in ("focus", "changes"):
                self.assertEqual([item["key"] for item in report[field]], ["C", "B", "A"])

    def test_portfolio_counts_status_once_and_preserves_focus_order(self):
        class CountedRow(dict):
            reads = 0

            def __getitem__(self, key):
                if key == "status":
                    self.reads += 1
                return super().__getitem__(key)

        rows = [
            CountedRow(project="Portal", key=str(n), status=status, done=n, total=5)
            for n, status in enumerate(("delivered", "blocked", "waiting", "active", "ready"))
        ]
        with patch.object(web.web_overview, "next_items", return_value=iter(())):
            overview = web.web_overview.portfolio_data(rows, "", 100, None, None)
        self.assertEqual(
            overview["projects"],
            [
                dict(
                    name="Portal",
                    issues=5,
                    done=10,
                    total=25,
                    blocked=2,
                    active=1,
                    delivered=1,
                    without_stages=4,
                    pending_delivery=0,
                )
            ],
        )
        self.assertEqual([row.reads for row in rows], [1] * 5)

        store = Store(self.path)
        with closing(store.db):
            for key in ("Z", "A"):
                store.write(key, "plan", "Sam", title="Issue " + key, project="Portal", now=100)
            store.write("B", "plan", "Sam", title="Issue B", project="Other", now=101)
        cache = web.web_overview.DailyCache()

        def focus(at, project=""):
            result = web.view(
                self.path, "view=portfolio&project=" + project, None, True, daily=cache, sample_time=at
            )
            return [item["title"] for item in result[2]["overview"]["focus"]]

        self.assertEqual(focus(86499), [])
        self.assertEqual(focus(86500), ["Issue A", "Issue Z"])
        self.assertEqual(focus(86501), ["Issue A", "Issue Z", "Issue B"])
        self.assertEqual(focus(86501, "Other"), ["Issue B"])

    def test_portfolio_larger_than_summary_cache_still_reuses_rows(self):
        cache = web.web_overview.DailyCache()
        store = Store(self.path)
        with closing(store.db) as db:
            store.write("S", "plan", "Sam", title="Checkout", project="Portal")
            template = json.loads(db.execute("SELECT body FROM summaries").fetchone()[0])
            limit = 2048
            with db:
                db.executemany(
                    "INSERT INTO summaries(feature, project, revision, body) VALUES (?,?,?,?)",
                    (
                        (str(i), "Portal", i + 2, json.dumps(dict(template, key=str(i))))
                        for i in range(limit)
                    ),
                )

            def read():
                return web.view(self.path, "view=portfolio", None, False, daily=cache)[2]["overview"]

            initial = read()
            self.assertEqual(initial["projects"][0]["issues"], limit + 1)
            self.assertEqual(read(), initial)
            self.assertEqual(len(cache._summaries), limit + 1)
            # A single issue replacement at the same sequence must not reuse old content.
            with db:
                db.execute("UPDATE summaries SET body=json_set(body,'$.total',7) WHERE feature='S'")
            previous = cache._summaries
            current = read()
            self.assertEqual(
                sum(previous.get(body) is row for body, row in cache._summaries.items()), limit
            )
            self.assertEqual(current["projects"][0]["total"], 7)
            self.assertEqual(len(cache._summaries), limit + 1)

    def test_summary_budget_counts_encoded_bytes_for_non_ascii_titles(self):
        cache = web.web_overview.DailyCache()
        store = Store(self.path)
        with closing(store.db) as db:
            store.write("P", "plan", "Sam", title="Café")
            with db:
                db.execute("UPDATE summaries SET body=json_set(body,'$.title','Café')")
            body = db.execute("SELECT body FROM summaries").fetchone()[0]
            with patch.object(web.web_overview, "SUMMARY_BUDGET", len(body)):
                self.assertEqual(cache.summaries(store, ())[0]["P"]["title"], "Café")
                self.assertFalse(cache._summaries)
            with patch.object(web.web_overview, "SUMMARY_BUDGET", len(body.encode())):
                cache.summaries(store, ())
                self.assertIn(body, cache._summaries)

    def test_summary_budget_and_oversized_entries(self):
        cache = web.web_overview.DailyCache()
        store = Store(self.path)
        with closing(store.db) as db:
            store.write("A", "plan", "Sam", title="Small")
            store.write("B", "plan", "Sam", title="Second")
            store.write("C", "plan", "Sam", title="Third")
            with db:
                db.execute(
                    "UPDATE summaries SET body=json_set(body,'$.title',?) WHERE feature='C'", ("x" * 4097,)
                )

            def scan():
                return cache.summaries(store, ())[0]

            with patch.object(web.web_overview, "SUMMARY_BUDGET", 0):
                self.assertEqual(len(scan()), 3)
                self.assertFalse(cache._summaries)
            with patch.object(web.web_overview, "SUMMARY_CAPACITY", 1):
                self.assertEqual(len(scan()), 3)
                self.assertEqual(len(cache._summaries), 1)
            rows = scan()
            self.assertEqual(len(cache._summaries), 2)
            self.assertIs(scan()["A"], rows["A"])
            self.assertIsNot(scan()["C"], rows["C"])
            with patch.object(store, "refresh", side_effect=RuntimeError):
                with self.assertRaises(RuntimeError):
                    scan()
            self.assertIs(scan()["A"], rows["A"])

    def test_overview_sidebar_matches_sql_across_scopes_and_pages(self):
        store = Store(self.path)
        with (
            closing(store.db),
            patch.object(web, "PAGE_SIZE", 2),
            patch.dict(os.environ, DAILIES_USER="Riley"),
        ):
            for key, project, at in (
                ("A", "One", 100),
                ("B", "One", 120),
                ("C", "One", 120),
                ("D", "Two", 130),
            ):
                store.write(key, "plan", "Sam", title="Issue " + key, project=project, now=at)
            store.write("D", "add", "Sam", name="Send", now=131)
            store.write("D", "wait", "Sam", id=1, user="Riley", on="me", detail="Review", now=132)
            for suffix in ("", "&project=One", "&project=One&page=9", "&project=None", "&page=1"):
                query = "view=portfolio" + suffix
                fast = web.view(self.path, query, None, True, sample_time=150)[2]
                # Whitespace forces the SQL path with an empty normalized search.
                original = web.view(self.path, query + "&q=%20", None, True, sample_time=150)[2]
                self.assertEqual(fast, original)
                self.assertEqual(fast["waitingCount"], 1)
            with self.assertRaises(Error):
                web.view(self.path, "view=portfolio&page=-1", None, True)

    def test_summary_reuse_tracks_content_and_keeps_live_status_fresh(self):
        cache = web.web_overview.DailyCache()
        now = datetime(2026, 12, 11, 12).timestamp()
        writer = Store(self.path, clock=lambda: now)
        with closing(writer.db):
            writer.write("A", "plan", "Sam", title="Checkout", project="Portal")
            writer.write("A", "add", "Sam", name="Ship")
            writer.write("A", "start", "Sam", id=1)

            def check(at):
                args = (self.path, "view=portfolio", None, True)
                cached = web.view(*args, daily=cache, sample_time=at)
                self.assertEqual(cached, web.view(*args, sample_time=at))
                return cached[2]["overview"]["projects"][0]

            self.assertEqual(check(now)["active"], 1)
            self.assertEqual(check(now + 86400)["active"], 0)
            self.assertEqual(check(now)["active"], 1)
            writer.write("A", "done", "Sam", id=1)
            self.assertEqual(check(now)["done"], 1)

    def test_issue_links_only_current_tasks_in_approved_milestones(self):
        writer = Store(self.path)
        self.addCleanup(writer.db.close)
        web.milestone_demo(writer)
        cache = web.web_overview.MilestoneCache()

        def work(tag=None):
            return web.view(
                self.path, "view=work&key=API-24", tag, True, milestones=cache, sample_time=123456
            )

        _, tag, body = work()
        self.assertEqual(
            [(m["id"], m["total"]) for m in body["issue"]["milestones"]], [("access", 1), ("profile", 2)]
        )
        plan = Project(writer, "Portal")
        draft = plan.run("export")
        draft["milestones"][1]["name"] = "New name"
        plan.run("draft", document=draft)
        self.assertEqual(work(tag)[0], 304)
        plan.run("apply", draft="v2")
        self.assertEqual(work(tag)[2]["issue"]["milestones"][1]["name"], "New name")
        writer.write("API-24", "add", "test", name="Later")
        groups = work()[2]["issue"]["milestones"]
        self.assertEqual(groups[-1], dict(id=None, name="Unassigned", done=0, total=1))

    def test_open_later_issue_in_large_milestone(self):
        writer = Store(self.path)
        self.addCleanup(writer.db.close)
        for n in range(26):
            key = f"X-{n:02}"
            writer.write(key, "plan", "test", title=key, project="Big")
            writer.write(key, "add", "test", name="One")
        query = "view=portfolio&project=Big&milestone=unassigned&taskIssue="
        for key, first, prev, nxt in [
            ("X-01", 0, None, "X-12"),
            ("X-19", 12, "X-00", "X-24"),
            ("X-25", 24, "X-12", None),
        ]:
            overview = web.view(self.path, query + key, None, True)[2]["overview"]
            group = overview["plan"]["groups"][0]
            self.assertEqual(group["window"], dict(start=first, previous=prev, next=nxt))
            self.assertIn(key, [i["key"] for i in group["issues"]])
            self.assertEqual(overview["taskScope"]["total"], 1)
            self.assertLessEqual(len(group["issues"]), 12)

    def test_portfolio_uses_approved_milestones_and_current_scope(self):
        now = datetime(2026, 12, 11, 15).timestamp()
        writer = Store(self.path, clock=lambda: now)
        self.addCleanup(writer.db.close)
        web.milestone_demo(writer)
        projects = web.view(self.path, "view=portfolio", None, True)[2]["overview"]["projects"]
        self.assertEqual([(p["name"], p["done"], p["total"]) for p in projects], [("Portal", 6, 10)])
        query = "view=portfolio&project=Portal"
        cache = web.web_overview.MilestoneCache()
        with patch("dailies.storage.time.time", return_value=now):
            status, tag, data = web.view(self.path, query, None, True, milestones=cache)
            self.assertEqual(status, 200)
            rows = data["overview"]["plan"]["groups"]
            briefing_query = "view=briefing&project=Portal"
            _, brief_tag, body = web.view(self.path, briefing_query, None, True, milestones=cache)
            self.assertEqual(body["briefing"]["goals"][1]["percent"], 60)
            profile = rows[1]
            self.assertEqual((profile["done"], profile["blocked"], profile["total"]), (3, 1, 5))
            self.assertEqual({i["key"] for i in profile["issues"]}, {"API-24", "QA-12", "WEB-14"})
            self.assertIn("test inbox", data["overview"]["focus"][0]["text"])
            plan = Project(writer, "Portal")
            draft = plan.run("export")
            draft["milestones"][1]["name"] = "Contact details"
            plan.run("draft", document=draft)
            self.assertEqual(web.view(self.path, query, tag, True, milestones=cache)[0], 304)
            seq = writer.latest_sequence()
            plan.run("apply", draft="v2")
            self.assertEqual(seq, writer.latest_sequence())
            self.assertEqual(
                web.view(self.path, briefing_query, brief_tag, True, milestones=cache)[2]["briefing"][
                    "goals"
                ][1]["name"],
                "Contact details",
            )
            status, _, data = web.view(self.path, query, tag, True, milestones=cache)
            self.assertEqual(status, 200)
            self.assertEqual(data["overview"]["plan"]["groups"][1]["name"], "Contact details")
            with patch.object(
                Store, "read", side_effect=AssertionError("Replayed unchanged issue history")
            ):
                fresh = web.view(self.path, query, None, True, milestones=cache)[2]
            self.assertEqual(fresh["overview"]["plan"]["groups"][1]["name"], "Contact details")
            read = Store.read
            replays = []

            def record_read(store, key):
                replays.append(key)
                return read(store, key)

            writer.write("WEB-14", "drop", "Riley", id=4, detail="Moved out of scope")
            with patch.object(Store, "read", record_read):
                updated = web.view(self.path, query, None, True, milestones=cache)[2]
            self.assertEqual(replays, ["WEB-14"])
            pilot = updated["overview"]["plan"]["groups"][2]
            self.assertTrue(pilot["scopeChanged"])
            writer.write("WEB-14", "add", "Riley", name="Later request")
            groups = web.view(self.path, briefing_query, None, True, milestones=cache)[2]["briefing"][
                "goals"
            ]
            self.assertIsNone(groups[2]["percent"])
            self.assertEqual((groups[-1]["id"], groups[-1]["total"]), (None, 1))

    def test_milestone_tasks_keep_only_assigned_leaves_and_ancestor_path(self):
        now = datetime(2026, 12, 11, 15).timestamp()
        writer = Store(self.path, clock=lambda: now)
        self.addCleanup(writer.db.close)
        web.milestone_demo(writer)
        writer.write("API-24", "add", "Sam", name="Excluded sibling", parent=4)
        # A person sees the new task and leaves it out of the next approved plan.
        plan = Project(writer, "Portal")
        document = plan.run("export", now=now)
        excluded = len(writer.read("API-24").tasks)
        for goal in document["milestones"]:
            if excluded in goal["tasks"].get("API-24", []):
                goal["tasks"]["API-24"].remove(excluded)
        plan.run("apply", draft=plan.run("draft", document=document, now=now)["draft"], now=now)
        query = "view=portfolio&project=Portal&milestone=profile&taskIssue=API-24"
        with patch("dailies.storage.time.time", return_value=now):
            overview = web.view(self.path, query, None, True)[2]["overview"]
            scope = overview["taskScope"]
            self.assertEqual(scope["total"], 2)
            self.assertEqual([task["id"] for task in scope["tasks"]], [2, 3, 4, 5])
            self.assertEqual(scope["tasks"][1]["children"], [4])
            self.assertEqual(scope["tasks"][2]["children"], [5])
            self.assertEqual(scope["tasks"][3]["status"], "waiting")
            self.assertEqual(scope["tasks"][3]["user"], "Sam")
            self.assertNotIn(
                "taskScope",
                web.view(self.path, query.replace("profile", "never"), None, True)[2]["overview"],
            )
            empty = web.view(self.path, query.replace("profile", "pilot"), None, True)[2]["overview"]
            self.assertEqual(empty["taskScope"]["tasks"], [])
            writer.write("API-24", "start", "Codex", user="Sam", id=5)
            writer.write("API-24", "result", "Codex", user="Sam", id=5, outcome="pass")
            scope = web.view(self.path, query, None, True)[2]["overview"]["taskScope"]
            self.assertEqual(scope["tasks"][3]["status"], "done")
            with self.assertRaisesRegex(Error, "Invalid task page"):
                web.view(self.path, query + "&taskPage=-1", None, True)

    def test_milestone_tasks_page_contains_shared_context_and_clamps_after_removal(self):
        writer = Store(self.path)
        self.addCleanup(writer.db.close)
        writer.write("PORT-1", "plan", "Sam", title="Account", project="Portal")
        writer.write("PORT-1", "add", "Sam", name="Shared parent")
        for i in range(21):
            writer.write("PORT-1", "add", "Sam", name=f"Check {i + 1}", parent=1)
        writer.write("PORT-1", "wait", "Sam", id=2, detail="Waiting for access")
        self.assertEqual(
            web.view(self.path, "view=portfolio&project=Portal", None, False)[2]["overview"]["plan"][
                "groups"
            ][0]["issues"][0]["next"]["rank"],
            0,
        )
        query = "view=portfolio&project=Portal&milestone=unassigned&taskIssue=PORT-1"
        scope = web.view(self.path, query, None, False)[2]["overview"]["taskScope"]
        self.assertEqual((scope["total"], scope["page"]), (21, 0))
        self.assertEqual(len(scope["tasks"]), 21)
        scope = web.view(self.path, query + "&taskPage=9", None, False)[2]["overview"]["taskScope"]
        self.assertEqual(scope["page"], 1)
        self.assertEqual([task["id"] for task in scope["tasks"]], [1, 22])
        writer.write("PORT-1", "drop", "Sam", id=22, detail="Removed from scope")
        scope = web.view(self.path, query + "&taskPage=1", None, False)[2]["overview"]["taskScope"]
        self.assertEqual((scope["total"], scope["page"]), (20, 0))

    def test_daily_counts_reconcile_after_changes_and_rollover(self):
        now = datetime(2026, 12, 11, 15).timestamp()
        earlier = now - 86400
        writer = Store(self.path, clock=lambda: now)
        self.addCleanup(writer.db.close)
        writer.write("A", "plan", "Sam", title="Contact form", project="Portal", now=earlier)
        for name in ("Old success", "Today’s success", "Obsolete"):
            writer.write("A", "add", "Sam", name=name, now=earlier)
        writer.write("A", "done", "Sam", id=1, now=earlier)
        writer.write("B", "plan", "Sam", title="Package", project="Dispatch", now=earlier)
        writer.write("B", "add", "Sam", name="Publish", now=earlier)
        cache = web.web_overview.DailyCache()
        with patch("dailies.storage.time.time", return_value=now) as clock:

            def briefing(project=""):
                return web.view(self.path, "view=briefing&project=" + project, None, False, cache)[2][
                    "briefing"
                ]

            self.assertEqual(briefing()["counts"]["opening"], 3)
            writer.write("A", "add", "Sam", name="New test")
            writer.write("A", "done", "Sam", id=2)
            writer.write("A", "drop", "Sam", id=3, detail="Deferred")
            writer.write("A", "reopen", "Sam", id=1)
            counts = briefing("Portal")["counts"]
            self.assertEqual(
                counts, dict(opening=2, added=1, removed=1, reopened=1, finished=1, remaining=2)
            )
            self.assertEqual(briefing()["counts"]["remaining"], 3)
            self.assertEqual(briefing()["changes"][0]["key"], "A")
            clock.return_value += 86400
            self.assertEqual(briefing()["counts"]["opening"], 3)
            self.assertEqual(briefing()["changes"], [])
            clock.return_value -= 86400
            writer.write("B", "suspend", "Sam")
            unplanned = web.view(self.path, "view=portfolio&project=Dispatch", None, False)[2]["overview"]
            self.assertIsNone(unplanned["plan"]["approved"])
            self.assertEqual(unplanned["plan"]["groups"][0]["name"], "Unassigned")
            self.assertEqual(unplanned["focus"][0]["kind"], "paused")
            self.assertEqual(briefing()["focus"][0]["key"], "B")

    def test_catch_up_briefing_matches_cli_and_ignores_routine_updates(self):
        now = datetime(2026, 12, 11, 15).timestamp()
        yesterday = datetime(2026, 12, 10, 18).timestamp()
        monday = datetime(2026, 12, 7, 9).timestamp()
        prior = datetime(2026, 12, 1, 9).timestamp()
        writer = Store(self.path)
        self.addCleanup(writer.db.close)
        for key, project in (("A", "Portal"), ("B", "Portal"), ("C", "Dispatch"), ("D", "Portal")):
            writer.write(key, "plan", "Sam", title=f"Work on {key}", project=project, now=prior)
            writer.write(key, "add", "Sam", name="Work", now=prior)
        writer.write("A", "done", "Sam", id=1, now=yesterday)
        writer.write("B", "done", "Sam", id=1, now=monday)
        writer.write("C", "done", "Sam", id=1, now=yesterday)
        writer.write("B", "note", "Sam", detail="Routine check", check_in=True, now=now)
        writer.write("D", "note", "Sam", detail="Routine check", check_in=True, now=now)
        cache = web.web_overview.DailyCache()
        milestones = web.web_overview.MilestoneCache()
        with (
            patch("dailies.storage.time.time", return_value=now),
            patch.dict(os.environ, DAILIES_DB=str(self.path)),
        ):

            def briefing(days):
                return web.view(
                    self.path,
                    f"view=briefing&project=Portal&days={days}",
                    None,
                    False,
                    cache,
                    milestones=milestones,
                )[2]["briefing"]

            today = briefing(1)
            self.assertEqual(today["changes"], [])
            self.assertEqual(today["counts"]["finished"], 0)
            three = briefing(3)
            self.assertEqual(three["start"], "2026-12-09")
            self.assertEqual([row["key"] for row in three["changes"]], ["A"])
            self.assertEqual((three["counts"]["opening"], three["counts"]["finished"]), (2, 1))
            week = briefing(7)
            self.assertEqual((week["start"], week["day"]), ("2026-12-05", "2026-12-11"))
            self.assertEqual([row["key"] for row in week["changes"]], ["A", "B"])
            self.assertEqual(week["changes"][1]["updated"], monday)
            self.assertEqual((week["counts"]["opening"], week["counts"]["finished"]), (3, 2))
            with patch.object(Store, "read", side_effect=AssertionError("Replayed an unchanged window")):
                self.assertEqual(briefing(3)["counts"], three["counts"])
                self.assertEqual(briefing(7)["changes"], week["changes"])
            cache.windows[7].revision += 1
            self.assertEqual(briefing(7)["changes"], week["changes"])
            with self.assertRaisesRegex(Error, "briefing window"):
                briefing(8)
            args = ["briefing", "--project", "Portal", "--days", "7"]
            with redirect_stdout(io.StringIO()) as output:
                cli.main([*args, "--json"])
            report = json.loads(output.getvalue())
            self.assertEqual(report["counts"], week["counts"])
            self.assertEqual(report["changes"], week["changes"])
            writer.write("D", "suspend", "Sam", now=now)
            with redirect_stdout(io.StringIO()) as output:
                cli.main(args)
            self.assertIn("Needs attention", output.getvalue())
            self.assertIn("Recent work", output.getvalue())
            empty = self.path.parent / "briefing-empty.db"
            with patch.dict(os.environ, DAILIES_DB=str(empty)), redirect_stdout(io.StringIO()) as output:
                cli.main(["briefing", "--json"])
            self.assertEqual(json.loads(output.getvalue())["counts"]["finished"], 0)
            with patch.dict(os.environ, DAILIES_DB=str(empty)), redirect_stdout(io.StringIO()) as output:
                cli.main(["briefing"])
            self.assertIn("0 open at start · 0 finished · 0 left", output.getvalue())
            self.assertNotIn("Needs attention", output.getvalue())
            self.assertFalse(empty.exists())

    @unittest.skipUnless(shutil.which("node"), "Requires Node.js for the offline viewer")
    def test_offline_delivery_matches_live_sidebar(self):
        from tools import demo_html

        with tempfile.TemporaryDirectory() as folder:
            data = demo_html.snapshot(Path(folder))
            queries = [
                f"view=work&key=UI-92&delivery={state}{scope}"
                for state in ("unknown", "pending", "delivered")
                for scope in ("", "&project=Portal", "&status=tasks-done")
            ]
            expected = []
            for query in queries:
                live = web.view(
                    Path(folder) / "sample.db", query, None, True, sample_time=demo_html.SAMPLE_TIME
                )[2]
                expected.append(
                    [[r["key"] for r in live["rows"]], live.get("issue", {}).get("key"), live["count"]]
                )
        script = """
        global.window = global;
        global.location = {hash:"#view=work"};
        const [data, queries] = JSON.parse(require("fs").readFileSync(0,"utf8"));
        global.document = {querySelector:()=>({textContent:JSON.stringify(data)})};
        require("./tools/demo_offline.js");
        Promise.all(queries.map(async q => {
          const response = await dailiesSnapshot("/api/work?"+q,{headers:{}});
          const body = await response.json();
          return [body.rows.map(row => row.key), body.issue?.key, body.count];
        })).then(results=>console.log(JSON.stringify(results)));
        """
        result = subprocess.check_output(
            ["node", "-e", script], input=json.dumps([data, queries]), text=True, cwd=demo_html.ROOT
        )
        self.assertEqual(json.loads(result), expected)

    @unittest.skipUnless(shutil.which("node"), "Requires Node.js for the offline viewer")
    def test_offline_lists_match_live(self):
        from tools import demo_html

        queries = [
            "view=more",
            "view=projects",
            "view=projects&q=riley",
            "view=projects&state=look",
            "view=people",
            "view=people&q=codex",
            "view=people&kind=assistant",
            "view=issues",
            "view=issues&open=next:1",
            "view=issues&state=waiting",
            "view=issues&sort=oldest",
            "view=issues&sort=project",
            "view=issues&project=Portal",
            "view=issues&q=portal",
            "view=issues&status=blocked",
            "view=issues&delivery=pending",
            "view=project&project=Portal",
            "view=project&project=Portal&state=working",
        ]
        with tempfile.TemporaryDirectory() as folder:
            data = json.loads(json.dumps(demo_html.snapshot(Path(folder))))
            path = Path(folder) / "sample.db"
            live = [
                web.view(path, query, None, True, sample_time=demo_html.SAMPLE_TIME)[2] for query in queries
            ]
        script = """
        global.window = global;
        global.location = {hash:"#view=work"};
        const [data, queries] = JSON.parse(require("fs").readFileSync(0,"utf8"));
        global.document = {querySelector:()=>({textContent:JSON.stringify(data)})};
        require("./tools/demo_offline.js");
        Promise.all(queries.map(async q => (await dailiesSnapshot("/api/work?"+q,{headers:{}})).json()))
          .then(results=>console.log(JSON.stringify(results)));
        """
        offline = json.loads(
            subprocess.check_output(
                ["node", "-e", script], input=json.dumps([data, queries]), text=True, cwd=demo_html.ROOT
            )
        )
        ignored = {"counts"}  # Chips that a page does not use, checked below where it does.
        for query, expected, found in zip(queries, json.loads(json.dumps(live)), offline, strict=True):
            with self.subTest(query=query):
                if "people" not in query:
                    self.assertEqual(found.get("counts"), expected.get("counts"))
                for name in expected.keys() - ignored:
                    self.assertEqual(found.get(name), expected[name], name)

    def test_offline_demo_has_real_calendar_windows(self):
        from tools.demo_html import snapshot

        with tempfile.TemporaryDirectory() as folder:
            data = snapshot(Path(folder))
        windows = data["briefing"]["Portal"]
        self.assertEqual(set(windows), {1, 3, 7})
        for days, stats in ((1, (0, 0)), (3, (1, 0)), (7, (1, 1))):
            with self.subTest(days=days):
                briefing = windows[days]
                changes = {entry["key"]: entry for entry in briefing["changes"]}
                self.assertNotIn("PORTAL-52", changes)
                counts = changes["PORTAL-51"]["counts"]
                self.assertEqual((counts["added"], counts["finished"]), stats)
                waiting = next(entry for entry in briefing["focus"] if entry["key"] == "PORTAL-51")
                self.assertIn("Support to approve", waiting["text"])
        self.assertEqual(windows[1]["overall"], windows[7]["overall"])
        self.assertEqual(data["briefing"][""][7]["days"], 7)
        self.assertIn("PORTAL-52", data["issues"])

    def test_loopback_refresh_and_routes(self):
        with web.server(self.path, 0, False) as http:
            self.assertEqual(http.server_address[0], "127.0.0.1")
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:

                def get(route, **headers):
                    with closing(HTTPConnection(*http.server_address, timeout=5)) as client:
                        client.request("GET", route, headers=headers)
                        response = client.getresponse()
                        return response.status, response.getheader("ETag"), response.read()

                for route in web.ASSETS:
                    status, _, content = get(route)
                    self.assertEqual(status, 200)
                    self.assertTrue(content)
                for route, kept in (("/fraunces-headline.woff2", "max-age=86400"), ("/now", "no-store")):
                    with closing(HTTPConnection(*http.server_address, timeout=5)) as client:
                        client.request("GET", route)
                        self.assertEqual(client.getresponse().getheader("Cache-Control"), kept)
                self.assertEqual(get("/", Host="foreign.example")[0], 403)
                self.assertEqual(get("/", Origin="https://foreign.example")[0], 403)
                self.assertEqual(get("/api/work")[0], 404)
                self.assertEqual(get("/../pyproject.toml")[0], 404)
                headers = {"X-Dailies": "1"}
                self.assertEqual(get("/api/update")[0], 404)
                with patch("dailies.updates.check", return_value={"status": "current"}) as check:
                    with patch.dict(os.environ):
                        os.environ.pop("DAILIES_UPDATE_CHECK", None)
                        self.assertEqual(
                            json.loads(get("/api/update?auto=1", **headers)[2])["status"], "disabled"
                        )
                        check.assert_not_called()
                    with patch.dict("os.environ", DAILIES_UPDATE_CHECK="0"):
                        self.assertEqual(
                            json.loads(get("/api/update?auto=1", **headers)[2])["status"], "disabled"
                        )
                        check.assert_not_called()
                        self.assertEqual(get("/api/update", **headers)[0], 200)
                        check.assert_called_once_with(False)
                    with patch.dict("os.environ", DAILIES_UPDATE_CHECK="1"):
                        self.assertEqual(get("/api/update?auto=1", **headers)[0], 200)
                        check.assert_called_with(True)
                self.assertEqual(get("/api/work", **headers)[0], 200)
                writer = Store(self.path)
                self.addCleanup(writer.db.close)
                writer.write("ABC-1", "plan", "Riley", title="Web", project="Demo")

                host = f"http://127.0.0.1:{http.server_port}"

                def set_priority(payload, origin=host):
                    with closing(HTTPConnection(*http.server_address, timeout=5)) as client:
                        client.request(
                            "POST",
                            "/api/settings",
                            json.dumps(payload),
                            {"Origin": origin, "X-Dailies": "1", "Content-Type": "application/json"},
                        )
                        return client.getresponse().status

                with patch.object(Path, "home", return_value=self.path.parent):
                    self.assertEqual(set_priority(None), 400)
                    self.assertEqual(
                        set_priority({"name": settings.PRIORITY, "issue": "ABC-1", "value": "future"}), 400
                    )
                    self.assertEqual(
                        set_priority({"name": settings.PRIORITY, "issue": "MISSING", "value": "pinned"}),
                        400,
                    )
                    self.assertEqual(
                        set_priority(
                            {"name": settings.PRIORITY, "issue": "ABC-1", "value": "pinned"}, "http://other"
                        ),
                        403,
                    )
                    latest = writer.latest_sequence()
                    self.assertEqual(
                        set_priority({"name": settings.PRIORITY, "issue": "ABC-1", "value": "pinned"}), 200
                    )
                    self.assertEqual(writer.latest_sequence(), latest)
                    self.assertEqual(
                        json.loads(get("/api/work", **headers)[2])["issue"]["priority"], "pinned"
                    )
                with patch("dailies.storage.time.time", return_value=writer.clock()):
                    status, tag, raw = get("/api/work", **headers)
                    self.assertEqual(status, 200)
                    self.assertEqual(json.loads(raw)["issue"]["total"], 0)
                    headers["If-None-Match"] = tag
                    self.assertEqual(get("/api/work", **headers), (304, tag, b""))
                    writer.write("ABC-1", "add", "Riley", name="Check dashboard")
                    status, revised, raw = get("/api/work", **headers)
                    self.assertNotEqual(tag, revised)
                    self.assertEqual(json.loads(raw)["issue"]["total"], 1)
                    self.assertEqual(get("/api/work?page=-1", **headers)[0], 503)
            finally:
                http.shutdown()
                thread.join()

    def test_launch(self):
        with (
            patch.object(web.ThreadingHTTPServer, "serve_forever"),
            patch.object(web.webbrowser, "open") as launch,
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(cli.main(["web", "--demo"]), 0)
            self.assertIn("http://127.0.0.1:", output.getvalue())
            self.assertIn("#view=team&tour=team", output.getvalue())
            launch.assert_called_once()
            self.assertEqual(cli.main(["web", "--no-open", "--port", "0"]), 0)
            self.assertRegex(output.getvalue(), r"http://127\.0\.0\.1:\d+/now ")
            launch.assert_called_once()
        with self.assertRaises(Error):
            web.server(self.path, 65536, False)
