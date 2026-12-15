"""Exercise the installed dashboard protocol with a real CLI writer and temporary SQLite data."""

import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing, redirect_stdout
from datetime import datetime
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from dailies import cli, priorities, seen, web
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
                priorities.save(self.path, "Riley", {"key": "OLD", "priority": "pinned"})
                priorities.save(self.path, "Riley", {"key": "LATER", "priority": "deprioritized"})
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
                priorities.save(self.path, "riley", {"key": "LATER", "priority": "normal"})
                self.assertEqual(keys(sidebar()[2]), [("OLD", "pinned"), ("LATER", "normal")])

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
                priorities.save(self.path, "Riley", {"key": "A", "priority": "pinned"})
                (next(self.path.parent.rglob("issues.json"))).write_text('{"A":"wrong"}')
                data = web.view(self.path, "", None, False)[2]
                self.assertFalse(data["priorityEnabled"])
                self.assertEqual(data["issue"]["key"], "A")

    def test_read_only_and_results(self):
        self.assertEqual(web.view(self.path, "", None, False)[2]["rows"], [])
        self.assertFalse(self.path.exists())
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA user_version=4")
        with self.assertRaisesRegex(Error, "dailies info"):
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

    def test_portfolio_larger_than_summary_cache_still_reuses_rows(self):
        cache = web.web_overview.DailyCache()
        store = Store(self.path)
        with closing(store.db) as db:
            store.write("S", "plan", "Sam", title="Checkout", project="Portal")
            template = json.loads(db.execute("SELECT body FROM summaries").fetchone()[0])
            limit = web.web_overview.SUMMARY_CAPACITY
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
            info = cache._decode.cache_info()
            self.assertEqual((info.currsize, info.hits), (limit, limit))

    def test_summary_reuse_tracks_content_and_keeps_live_status_fresh(self):
        cache = web.web_overview.DailyCache()
        decode = cache.decoder()
        body = '{"key":"A","title":"Original"}'
        self.assertIs(decode(body), decode(body))
        self.assertEqual(decode(body.replace("Original", "Restored"))["title"], "Restored")
        large = json.dumps({"title": "a" * 4096})
        self.assertEqual(decode(large), json.loads(large))
        self.assertIsNot(decode(large), decode(large))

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
                            "/api/priority",
                            json.dumps(payload),
                            {"Origin": origin, "X-Dailies": "1", "Content-Type": "application/json"},
                        )
                        return client.getresponse().status

                with patch.object(Path, "home", return_value=self.path.parent):
                    self.assertEqual(set_priority(None), 409)
                    self.assertEqual(set_priority({"key": "ABC-1", "priority": "future"}), 409)
                    self.assertEqual(set_priority({"key": "MISSING", "priority": "pinned"}), 409)
                    self.assertEqual(
                        set_priority({"key": "ABC-1", "priority": "pinned"}, "http://other"), 403
                    )
                    latest = writer.latest_sequence()
                    self.assertEqual(set_priority({"key": "ABC-1", "priority": "pinned"}), 204)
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
            launch.assert_called_once()
        with self.assertRaises(Error):
            web.server(self.path, 65536, False)
