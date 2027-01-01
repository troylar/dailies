"""What was done, what is happening now and what is next. Expected results are written by hand here."""

import io
import json
import os
import tempfile
import threading
import time
import unittest
from contextlib import closing, contextmanager, redirect_stdout
from datetime import datetime
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from dailies import cli, live_board, live_tools, status_updates, web
from dailies.milestones import Project
from dailies.reports import overview
from dailies.server import everywhere
from dailies.storage import Store
from dailies.tracker import Error

PORTAL = "github.com/example/portal"
MINUTE, HOUR, DAY = 60, 3600, 86400


class BoardCase(unittest.TestCase):
    """A made-up morning: Tuesday January 13, 2026, 8:00 AM in New York."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve() / "work.db"
        self.addCleanup(time.tzset)
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=temp.name,
                TZ="America/New_York",
                DAILIES_DB=str(self.path),
                DAILIES_USER="Riley",
                DAILIES_FEATURE="",
                DAILIES_SESSION="",
            )
        )
        time.tzset()
        self.now = datetime(2026, 1, 13, 8).timestamp()

    def run_cli(self, at, *args):
        with patch("time.time", return_value=at), redirect_stdout(io.StringIO()) as output:
            self.code = cli.main(args)
        return output.getvalue()

    def do(self, ago, *args):
        """Run one command some seconds before now. It must succeed."""
        output = self.run_cli(self.now - ago, *args)
        self.assertEqual(self.code or 0, 0, output)
        return output

    @contextmanager
    def store(self):
        store = Store(self.path)
        with closing(store.db):
            yield store

    def issue(self, key, *tasks, project="Portal", title=None, ago=3 * DAY):
        self.do(ago, "plan", key, title or f"Title of {key}", "--project", project)
        for task in tasks:
            self.do(ago, "add", key, task)

    def post(self, ago, **changes):
        """Report something that happened some seconds before now."""
        document = dict(dict(version=1, source="assistant", actor="Codex"), **changes)
        document.setdefault("happened_at", status_updates.utc(self.now - ago))
        with patch("sys.stdin", io.TextIOWrapper(io.BytesIO(json.dumps(document).encode()))):
            [result] = json.loads(self.run_cli(self.now - ago, "post", "--json"))["updates"]
            self.assertNotEqual(result["result"], "refused", result)

    def link_repository(self, repository=PORTAL):
        self.do(3 * DAY, "project", "repo", "Portal", "--add", "--remote", f"https://{repository}")

    def commit(self, ago, sha, key="A-1", subject="Save drafts", **changes):
        data = dict(commit=sha * 40, subject=subject)
        return self.post(
            ago,
            **dict(id=sha, kind="commit", repository=PORTAL, issue_key=key, data=data) | changes,
        )

    def tool(self, scope, name, ago, *, outcome="finished", issue="A-1", provider="Claude Code"):
        started = self.now - ago
        with self.store() as store, store.db:
            live_tools.ensure_tables(store.db)
            count = store.db.execute("SELECT count(*) FROM live_tools").fetchone()[0]
            store.db.execute(
                "INSERT INTO live_tools VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    f"call-{count}",
                    count + 1,
                    scope,
                    provider,
                    name,
                    started,
                    None if outcome == "running" else started + 1,
                    outcome,
                    "[]",
                    issue,
                ),
            )

    def approve(self, project, *goals):
        with (
            patch("time.time", return_value=self.now - HOUR),
            self.store() as store,
        ):
            plan = Project(store, project)
            document = plan.run("export")
            document["milestones"] = [
                dict(id=name.lower(), name=name, goal=name, tasks=tasks) for name, tasks in goals
            ]
            plan.run("apply", draft=plan.run("draft", document=document)["draft"], user="Riley")

    def page(self, query="", etag=None, **options):
        with patch("time.time", return_value=self.now):
            return web.view(self.path, "view=now&" + query, etag, False, **options)

    def report(self, *args, query=""):
        """Read the report both ways. The terminal and the page must agree."""
        shown = json.loads(self.run_cli(self.now, "now", *args, "--json"))
        status, _, page = self.page(query)
        self.assertEqual(status, 200)
        self.assertFalse(page.pop("demo"))
        page.pop("settings")  # Only a browser needs these.
        page.pop("day", None)  # The page's lanes, which tests/test_day.py covers.
        self.pictures = page.pop("pictures", None)
        self.assertEqual(page, shown)
        return shown

    def states(self, report=None):
        items = (report or self.report())["now"]["items"]
        return [(item["state"], item["key"], item["text"]) for item in items]


class Periods(BoardCase):
    def test_named_periods_use_the_local_clock(self):
        for value, expected in (
            ("5h", datetime(2026, 1, 13, 3)),
            ("overnight", datetime(2026, 1, 12, 18)),
            ("today", datetime(2026, 1, 13)),
            ("7d", datetime(2026, 1, 6, 8)),
        ):
            with self.subTest(value):
                self.assertEqual(live_board.period(value, self.now)["since"], expected.timestamp())

    def test_evening_stays_6_pm_when_the_clocks_change(self):
        # Clocks went forward an hour at 2 AM on March 8, 2026.
        morning = datetime(2026, 3, 8, 8).timestamp()
        since = live_board.period("overnight", morning)["since"]
        self.assertEqual(datetime.fromtimestamp(since), datetime(2026, 3, 7, 18))
        self.assertEqual(morning - since, 13 * HOUR)

    def test_exact_times_and_limits(self):
        chosen = live_board.period("2026-01-13T10:30:00Z", self.now)
        self.assertEqual((chosen["id"], chosen["label"]), ("custom", "since 5:30 AM"))
        self.assertEqual(live_board.period("2026-01-12T21:00", self.now)["label"], "since Jan 12, 9:00 PM")
        for value, message in (
            ("yesterday", "Choose 5h, overnight, today, 7d or an ISO 8601 time"),
            ("2026-01-13T09:00", "in the past"),
            ("2025-12-01", "last 31 days"),
        ):
            with self.subTest(value), self.assertRaisesRegex(Error, message):
                live_board.period(value, self.now)


class Done(BoardCase):
    def test_overnight_work_is_grouped_by_issue(self):
        self.issue("A-1", "Save drafts", "Restore drafts", "Old work")
        self.issue("B-1", "Send it", project="Billing")
        self.do(2 * DAY, "done", "A-1", "3")
        self.do(5 * HOUR, "done", "A-1", "1", "--agent", "Codex")
        self.do(4 * HOUR, "done", "A-1", "2")
        self.do(3 * HOUR, "pr", "A-1", "example/portal#7", "open", "--title", "Drafts")
        self.do(2 * HOUR, "pr", "A-1", "example/portal#7", "merged")
        report = self.report()
        done = report["done"]
        self.assertEqual(done["counts"], dict(tasks=2, commits=0, merged=1, stages=0, moved=0))
        self.assertEqual((done["total"], report["projects"]), (1, ["Billing", "Portal"]))
        [row] = done["issues"]
        self.assertEqual(row["text"], "2 tasks finished, 1 pull request merged")
        self.assertEqual(
            [(item["kind"], item["text"], item["url"]) for item in row["items"]],
            [
                ("merged", "Pull request #7, Drafts", "https://github.com/example/portal/pull/7"),
                ("task", "Restore drafts", None),
                ("task", "Save drafts", None),
            ],
        )
        self.assertEqual(row["items"][-1]["actor"], "Codex")
        self.assertEqual(report["headline"], "2 tasks finished, none in progress")
        # The last week adds the older task. The last hour has nothing.
        self.assertEqual(self.report("--since", "7d", query="since=7d")["done"]["counts"]["tasks"], 3)
        recent = self.report("--since", "2026-01-13T07:30", query="since=2026-01-13T07:30")
        self.assertEqual((recent["done"]["issues"], recent["headline"][:7]), ([], "Nothing"))

    def test_reopened_work_is_not_done(self):
        self.issue("A-1", "Save drafts")
        self.do(3 * HOUR, "done", "A-1", "1")
        self.do(2 * HOUR, "reopen", "A-1", "1", "Still loses text")
        self.assertEqual(self.report()["done"]["issues"], [])

    def test_commits_count_when_they_happened(self):
        self.issue("A-1", "Save drafts")
        self.link_repository()
        self.commit(3 * HOUR, "a")
        self.commit(3 * HOUR, "a")  # The same report twice.
        # Yesterday's commit, reported this morning, belongs to yesterday.
        self.commit(HOUR, "b", happened_at=status_updates.utc(self.now - 2 * DAY))
        self.commit(2 * HOUR, "c", data=dict(commit="c" * 40), repository=PORTAL)
        [row] = self.report()["done"]["issues"]
        self.assertEqual((row["text"], row["more"]), ("2 commits", 0))
        self.assertEqual([item["text"] for item in row["items"]], ["Commit ccccccc", "Save drafts"])
        self.assertEqual(row["items"][1]["url"], f"https://{PORTAL}/commit/{'a' * 40}")
        self.assertEqual(self.report()["headline"], "2 commits made, none in progress")

    def test_commits_outside_github_have_no_invented_link(self):
        self.issue("A-1")
        self.link_repository("git.example.com/team/portal")
        self.commit(HOUR, "a", repository="git.example.com/team/portal")
        self.assertIsNone(self.report()["done"]["issues"][0]["items"][0]["url"])

    def test_delivery_steps_and_moved_items(self):
        self.issue("A-1", "Save drafts")
        self.do(DAY * 2, "stages", "A-1", "Merged", "Released")
        self.do(DAY * 2, "link", "A-1", "https://example.atlassian.net/browse/A-1")
        self.do(3 * HOUR, "done", "A-1", "1")
        self.do(2 * HOUR, "stage", "A-1", "Merged")
        data = dict(link="https://example.atlassian.net/browse/A-1", status="In Review")
        self.post(HOUR, id="s", kind="status", source="jira", issue_key="A-1", data=data)
        self.do(HOUR, "note", "A-1", "Just a note")
        report = self.report()
        [row] = report["done"]["issues"]
        self.assertEqual(row["text"], "1 task finished, 1 delivery step confirmed, 1 status change")
        self.assertEqual(row["items"][0]["text"], "Jira A-1 moved to In Review")
        self.assertFalse(row["delivered"])
        # Finished tasks never read as delivered.
        self.assertEqual(report["next"]["issues"][0]["text"], "Confirm Released")
        self.do(MINUTE, "stage", "A-1", "Released")
        report = self.report()
        self.assertTrue(report["done"]["issues"][0]["delivered"])
        self.assertEqual((report["next"]["open"], report["next"]["issues"]), (0, []))

    def test_long_lists_keep_true_counts(self):
        for number in range(live_board.DONE_ISSUES + 2):
            self.issue(f"A-{number}", "Task")
            self.do(HOUR + number, "done", f"A-{number}", "1")
        for number in range(live_board.DONE_ITEMS):
            self.do(MINUTE, "add", "A-0", f"Extra {number}")
            self.do(MINUTE, "done", "A-0", str(number + 2))
        self.issue("A-99", "x" * 500)
        self.do(30, "done", "A-99", "1")
        done = self.report()["done"]
        self.assertEqual(done["total"], live_board.DONE_ISSUES + 3)
        self.assertEqual(done["counts"]["tasks"], live_board.DONE_ISSUES + live_board.DONE_ITEMS + 3)
        self.assertEqual(len(done["issues"]), live_board.DONE_ISSUES)
        self.assertEqual(
            (done["issues"][0]["key"], len(done["issues"][0]["items"][0]["text"])), ("A-99", 160)
        )
        self.assertEqual((len(done["issues"][1]["items"]), done["issues"][1]["more"]), (5, 1))
        self.assertIn("  3 more issues\n", self.run_cli(self.now, "now"))


class Now(BoardCase):
    def test_every_open_issue_has_one_plain_state(self):
        for key in ("ASK", "FAIL", "GO", "WAIT", "OLD", "IDLE", "PAUSED"):
            self.issue(key, "First")
            self.do(3 * DAY, "add", key, "Second", "--test")
        self.do(3 * HOUR, "wait", "ASK", "1", "--on", "Riley", "Which format?", "--agent", "Codex")
        self.do(3 * HOUR, "wait", "WAIT", "1", "--on", "Priya", "Copy review")
        self.do(2 * HOUR, "result", "FAIL", "2", "fail", "3 tests fail")
        self.do(5 * MINUTE, "start", "GO", "1", "--agent", "Codex")
        # An assistant that went silent three hours ago is not working.
        self.do(3 * HOUR, "start", "OLD", "1", "--agent", "Codex")
        self.do(5 * MINUTE, "start", "PAUSED", "1")
        self.do(4 * MINUTE, "pause", "PAUSED")
        report = self.report()
        [ask] = report["now"]["needs_you"]
        self.assertEqual(
            (ask["key"], ask["text"], ask["at"]), ("ASK", "Which format?", self.now - 3 * HOUR)
        )
        self.assertEqual(ask["who"][0]["actor"], "Codex")
        self.assertEqual(
            self.states(report),
            [
                ("stuck", "FAIL", "Second · 3 tests fail"),
                ("working", "GO", "First"),
                ("waiting", "WAIT", "Waiting for Priya: Copy review"),
                ("quiet", "OLD", "First"),
            ],
        )
        self.assertEqual([who["actor"] for who in report["now"]["items"][3]["who"]], ["Codex"])
        self.assertEqual(report["now"]["counts"], dict(needs_you=1, stuck=1, working=1, waiting=1, quiet=1))
        # Issues that somebody is on are not repeated under Next.
        self.assertEqual([row["key"] for row in report["next"]["issues"]], ["IDLE", "PAUSED"])
        self.assertEqual(report["next"]["issues"][1]["text"], "Paused")
        self.assertIn(
            "Needs you\n  ASK · Title of ASK · Codex · Which format? · ", self.run_cli(self.now, "now")
        )
        # The same request is not Riley's when Priya looks.
        theirs = json.loads(self.run_cli(self.now, "now", "--user", "priya", "--json"))["now"]
        self.assertEqual([row["key"] for row in theirs["needs_you"]], ["WAIT"])
        self.assertIn(("waiting", "ASK", "Waiting for Riley: Which format?"), self.states(dict(now=theirs)))

    def test_every_kind_of_wait(self):
        self.issue("STAGE", "Task")
        self.do(2 * DAY, "stages", "STAGE", "Released")
        self.do(HOUR, "stage", "STAGE", "Released", "--wait", "Store approval")
        for status, key in (
            ("review", "PR-1"),
            ("changes", "PR-2"),
            ("approved", "PR-3"),
            ("closed", "PR-4"),
        ):
            self.issue(key, "Task")
            self.do(2 * HOUR, "pr", key, f"example/portal#{key[-1]}", "open")
            self.do(HOUR, "pr", key, f"example/portal#{key[-1]}", status)
        self.issue("HAND", "Task")
        self.do(2 * HOUR, "session", "HAND", "start", "s1", "--agent", "Codex")
        self.do(HOUR, "session", "HAND", "handoff", "s1", "--agent", "Codex", "--note", "Finish the tests")
        self.issue("PLAIN", "Task")
        self.do(HOUR, "wait", "PLAIN", "1", "Vendor reply")
        self.assertEqual(
            {key: text for state, key, text in self.states() if state == "waiting"},
            {
                "STAGE": "Released: Store approval",
                "PR-1": "Pull request #1 waiting for review",
                "PR-2": "Pull request #2 has requested changes",
                "PR-3": "Pull request #3 approved, not merged yet",
                "HAND": "Ready to pick up: Finish the tests",
                "PLAIN": "Task · Vendor reply",
            },
        )

    def test_sessions_and_steps(self):
        self.issue("OPEN", "Task")
        self.do(5 * MINUTE, "session", "OPEN", "start", "s1", "--agent", "Codex")
        self.issue("BOTH", "Task")
        self.do(6 * MINUTE, "session", "BOTH", "start", "s2", "--agent", "Codex")
        self.do(4 * MINUTE, "begin", "BOTH", "Unit tests", "--agent", "Codex")
        self.issue("LEFT", "Task")
        self.do(3 * HOUR, "session", "LEFT", "start", "s3", "--agent", "Copilot")
        report = self.report()
        self.assertEqual(
            self.states(report),
            [
                ("working", "BOTH", "Unit tests"),
                ("working", "OPEN", "Session open"),
                ("quiet", "LEFT", "Session open"),
            ],
        )
        self.assertEqual([len(item["who"]) for item in report["now"]["items"]], [1, 1, 1])

    def test_assistant_activity_without_a_reported_task(self):
        self.issue("A-1", "Task")
        self.issue("A-2", "Task")
        self.issue("A-3", "Task", project="Billing")
        self.do(5 * MINUTE, "start", "A-2", "1", "--agent", "Claude")
        self.tool("one", "Edit", 3 * MINUTE)
        self.tool("one", "Tests", 1 * MINUTE, outcome="running")
        self.tool("one", "Shell", 4 * MINUTE)
        self.tool("two", "Lint", 2 * MINUTE, issue="A-2")
        self.tool("three", "Edit", 5 * MINUTE, issue=None, provider="Codex")
        self.tool("four", "Edit", 11 * MINUTE, issue="A-3")  # Too old to prove that somebody is working.
        self.tool("five", "Edit", 5 * MINUTE, issue="A-3", outcome="stale")
        report = self.report()
        items = {item["key"]: item for item in report["now"]["items"]}
        self.assertEqual(set(items), {"A-1", "A-2", None})
        self.assertEqual((items["A-1"]["text"], items["A-1"]["at"]), ("Running tests", self.now))
        # "Claude" reported the task and "Claude Code" was observed. That is one assistant.
        self.assertEqual([who["actor"] for who in items["A-2"]["who"]], ["Claude"])
        self.assertEqual(items["A-2"]["text"], "Using Lint")
        self.assertEqual(
            (items[None]["title"], items[None]["project"]), ("Work not linked to an issue", None)
        )
        self.assertIn("Working · Work not linked to an issue · Codex", self.run_cli(self.now, "now"))

    def test_a_session_that_links_its_branch_shows_once(self):
        self.issue("A-1", "Task")
        self.tool("one", "Shell", 3 * MINUTE, issue=None)
        self.assertEqual(self.states(), [("working", None, "Running commands")])
        self.tool("one", "Edit", 2 * MINUTE)
        self.assertEqual(self.states(), [("working", "A-1", "Editing files")])
        self.tool("two", "Tests", 4 * MINUTE, issue=None)  # Somebody else stays unlinked.
        self.assertEqual(
            self.states(), [("working", "A-1", "Editing files"), ("working", None, "Running tests")]
        )
        self.tool("one", "Shell", 1 * MINUTE, issue=None)  # The first session left its issue again.
        self.assertEqual([key for _, key, _ in self.states()], [None, "A-1", None])
        self.tool("one", "Tests", 90, outcome="running")  # An older call still runs on the issue.
        self.assertEqual([key for _, key, _ in self.states()], ["A-1", None, None])

    def test_a_call_across_a_pause_does_not_prove_work(self):
        self.issue("A-1", "Task")
        self.do(6 * MINUTE, "pause", "A-1")
        self.do(4 * MINUTE, "resume", "A-1")
        self.tool("one", "Tests", 8 * MINUTE, outcome="running")
        report = self.report()
        self.assertEqual(self.states(report), [])
        self.assertEqual([row["key"] for row in report["next"]["issues"]], ["A-1"])
        self.tool("two", "Edit", 2 * MINUTE)  # Started after the pause ended.
        self.assertEqual(self.states(), [("working", "A-1", "Editing files")])

    def test_a_busy_project_does_not_hide_another(self):
        self.issue("A-1", "Task")
        self.issue("B-1", "Task", project="Billing")
        self.tool("one", "Edit", 5 * MINUTE, issue="B-1")
        for _ in range(live_tools.MAX_ROWS):
            self.tool("two", "Tests", 2 * MINUTE)
        self.assertEqual({item["key"] for item in self.report()["now"]["items"]}, {"A-1", "B-1"})
        report = self.report("--project", "Billing", query="project=Billing")
        self.assertEqual(self.states(report), [("working", "B-1", "Editing files")])
        self.assertEqual(report["next"]["issues"], [])

    def test_long_lists_keep_true_counts_and_never_reappear_as_next(self):
        extra = 3
        for number in range(live_board.NOW_ITEMS + extra):
            self.issue(f"A-{number}", "Task")
            self.do(5 * MINUTE, "start", f"A-{number}", "1")
        report = self.report()
        self.assertEqual(len(report["now"]["items"]), live_board.NOW_ITEMS)
        self.assertEqual(report["now"]["counts"]["working"], live_board.NOW_ITEMS + extra)
        self.assertEqual(report["next"]["issues"], [])


class Next(BoardCase):
    def test_nearest_due_date_then_priority(self):
        for key, due, priority in (
            ("LATE", "2026-01-10", None),
            ("SOON", "2026-01-20", None),
            ("FAR", "2026-06-01", None),
            ("HIGH", None, "P0"),
        ):
            self.issue(key, "Task")
            args = [*(["--due", due] if due else []), *(["--priority", priority] if priority else [])]
            self.do(DAY, "roadmap", key, *args)
        self.issue("PLAIN", "One", "Two")
        self.issue("EMPTY")
        self.issue("FULL", "Task")
        self.do(2 * DAY, "done", "FULL", "1")
        self.do(MINUTE, "start", "SOON", "1")
        self.do(MINUTE, "start", "FAR", "1")
        report = self.report()
        rows = [(row["key"], row["text"], row["overdue"]) for row in report["next"]["issues"]]
        self.assertEqual(
            rows,
            [
                ("LATE", "1 task left", True),
                ("SOON", "1 task left", False),  # Due soon, so it stays here while somebody is on it.
                ("HIGH", "1 task left", False),
                ("EMPTY", "No tasks yet", False),
                ("PLAIN", "2 tasks left", False),
                ("FULL", "All tasks finished, delivery not recorded", False),
            ],
        )
        self.assertEqual((report["next"]["open"], report["next"]["issues_total"]), (7, 6))
        text = self.run_cli(self.now, "now")
        self.assertIn("LATE · Title of LATE · 1 task left · Overdue, was due 2026-01-10", text)
        self.assertIn("Due 2026-01-20", text)
        self.assertIn("7 open issues in total", text)

    def test_share_done_counts_milestones_past_the_shown_ones(self):
        for number in range(live_board.MILESTONES + 5):
            self.issue(f"M-{number}", "First", project=f"Project {number}")
            self.do(DAY, "add", f"M-{number}", "Second")
            self.approve(f"Project {number}", ("Pilot", {f"M-{number}": [1, 2]}))
            self.do(HOUR, "done", f"M-{number}", "1")
        report = self.report()["next"]
        self.assertEqual(len(report["milestones"]), live_board.MILESTONES)
        self.assertEqual((report["done"], report["total"], report["percent"]), (25, 50, 50))

    def test_a_plan_past_the_shown_milestones_still_needs_review_across_projects(self):
        for number in range(live_board.MILESTONES):
            self.issue(f"M-{number}", "First", project=f"Project {number:02}")
            self.approve(f"Project {number:02}", ("Pilot", {f"M-{number}": [1]}))
        self.issue("Z-1", "Keep", "Leave out", project="Zed")
        self.approve("Zed", ("Pilot", {"Z-1": [1, 2]}))
        self.do(MINUTE, "done", "Z-1", "1")
        self.do(MINUTE, "drop", "Z-1", "2", "Deferred")
        report = self.report()["next"]
        self.assertNotIn("Zed", [goal["project"] for goal in report["milestones"]])
        part = everywhere.Part("Alpha", "tag", dict(next=report), frozenset(), frozenset())
        merged = everywhere.upcoming([part], everywhere.Keys([part]), self.now)
        self.assertIsNone(merged["percent"])

    def test_share_done_has_no_percentage_while_a_plan_needs_review(self):
        self.issue("A-1", "Keep", "Leave out")
        self.assertIsNone(self.report()["next"]["percent"])
        self.approve("Portal", ("Pilot", {"A-1": [1, 2]}))
        self.do(MINUTE, "done", "A-1", "1")
        self.do(MINUTE, "drop", "A-1", "2", "Deferred")
        report = self.report()["next"]
        # One of one task left is done, but nobody approved the smaller plan.
        self.assertEqual((report["done"], report["total"], report["percent"]), (1, 1, None))

    def test_unfinished_workflow_is_not_called_finished(self):
        self.issue("A-1", "Task")
        self.do(2 * DAY, "begin", "A-1", "Unit tests")
        self.do(2 * DAY - 60, "done", "A-1", "1")
        self.assertNotIn("finished", str(self.report()["next"]["issues"]))
        self.assertEqual(
            live_board.next_step(dict(status="active", total=1, left=0)), "Workflow steps left"
        )

    def test_milestones_use_the_shared_progress(self):
        self.issue("A-1", "One", "Two", "Three", "Four")
        self.issue("A-2", "Loose")
        self.issue("B-1", "Task", project="Billing")
        self.do(2 * DAY, "done", "A-1", "1")
        self.do(2 * DAY, "done", "A-1", "4")
        self.approve("Portal", ("Finished", {"A-1": [4]}), ("Login", {"A-1": [1, 2, 3]}))
        report = self.report()
        goals = [
            (row["name"], row["done"], row["total"], row["percent"]) for row in report["next"]["milestones"]
        ]
        self.assertEqual(goals, [("Login", 1, 3, 33), ("Finished", 1, 1, 100)])
        self.assertEqual(report["next"]["milestones"][0]["due"], None)
        self.assertEqual(report["next"]["unplanned"], [dict(project="Portal", tasks=1)])
        text = self.run_cli(self.now, "now")
        self.assertIn("Portal · Login · 33%, 1 of 3 tasks · No date set", text)
        self.assertIn("Portal · 1 open task not in a milestone", text)
        billing = self.report("--project", "Billing", query="project=Billing")
        self.assertEqual((billing["next"]["milestones"], billing["project"]), ([], "Billing"))
        self.assertEqual([row["key"] for row in billing["next"]["issues"]], ["B-1"])
        portal = self.report("--project", "Portal", query="project=Portal")
        self.assertEqual(len(portal["next"]["milestones"]), 2)
        self.approve("Portal", ("Login", {"A-1": [1, 2, 3, 4], "A-2": [1]}))
        self.assertEqual(self.report()["next"]["unplanned"], [])

    def test_progress_wording(self):
        for goal, expected in (
            (dict(total=0, done=0, percent=None), "No tasks"),
            (dict(total=4, done=1, percent=None), "Plan needs review, 1 of 4 tasks"),
        ):
            self.assertEqual(live_board.progress(goal), expected)


class Missing(BoardCase):
    def test_old_sources_and_unmatched_commits_are_said_out_loud(self):
        self.issue("A-1", "Task")
        self.issue("B-1", "Task", project="Billing")
        self.link_repository()
        self.do(2 * DAY, "link", "A-1", "https://example.atlassian.net/browse/A-1")
        check = dict(kind="source_check", source="jira", repository=PORTAL)
        self.assertEqual(self.gaps(), [])  # Nobody has set up a check, so none is late.
        self.post(2 * DAY, id="old", data=dict(result="complete"), **check)
        self.assertEqual(self.gaps(), ["Jira for Portal: checked 2 d ago · old"])
        self.post(MINUTE, id="new", data=dict(result="complete"), **check)
        self.assertEqual(self.gaps(), [])
        for number, sha in enumerate("de", 1):
            with patch("time.time", return_value=self.now - HOUR), self.store() as store:
                document = dict(
                    version=1,
                    id=sha,
                    kind="commit",
                    source="git",
                    actor="Codex",
                    happened_at=status_updates.utc(self.now - HOUR),
                    repository=PORTAL,
                    data=dict(commit=sha * 40, subject="Tidy up"),
                )
                result = status_updates.apply(store, document, "Riley", hold="No issue in the branch name")
                self.assertEqual(result["result"], "unmatched")
            text = "1 commit does not match an issue" if number == 1 else "2 commits do not match an issue"
            self.assertEqual(self.gaps(), [text])
        self.assertIn("Could be missing\n  2 commits", self.run_cli(self.now, "now"))
        self.assertEqual(self.report("--project", "Billing", query="project=Billing")["gaps"], [])

    def gaps(self):
        return [gap["text"] for gap in self.report()["gaps"]]

    def test_nothing_recorded_yet(self):
        text = self.run_cli(self.now, "now")
        self.assertIn("Nothing here yet.", text)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.page(), (200, "", dict(projects=[], demo=False)))

    def test_activity_shows_before_the_first_issue(self):
        with self.store():
            pass
        self.assertTrue(self.report()["empty"])
        self.tool("one", "Edit", 5 * MINUTE, issue=None, provider="Codex")
        report = self.report()
        self.assertEqual((report["empty"], report["projects"]), (False, []))
        text = self.run_cli(self.now, "now")
        self.assertNotIn("Nothing here yet.", text)
        self.assertIn("Working · Work not linked to an issue · Codex", text)

    def test_quiet_night_says_what_it_does_not_know(self):
        self.issue("A-1", "Task")
        text = self.run_cli(self.now, "now")
        self.assertIn("All projects · Nothing reported finished, none in progress", text)
        self.assertIn("Done since 6 PM yesterday\n  Nothing was reported as finished.", text)
        self.assertIn("Now\n  Nobody has reported work in progress.", text)


class Requests(BoardCase):
    def test_unknown_project_and_period_are_explained(self):
        self.issue("A-1", "Task")
        for query, message in (("project=Nope", "No issues in this project"), ("since=soon", "Choose 5h")):
            status, _, result = self.page(query)
            self.assertEqual(status, 400)
            self.assertIn(message, result["error"])
        with self.assertRaisesRegex(Error, "No issues in this project"):
            self.run_cli(self.now, "now", "--project", "Nope")

    def test_unchanged_work_is_not_sent_again(self):
        self.issue("A-1", "Task")
        cache, daily = live_board.BoardCache(), web.web_overview.DailyCache()
        status, tag, first = self.page(board=cache, daily=daily)
        self.assertEqual((status, first), (200, self.page()[2]))
        self.assertEqual(self.page(etag=tag, board=cache, daily=daily), (304, tag, None))
        self.assertEqual(self.page("since=5h", etag=tag, board=cache, daily=daily)[0], 200)
        self.do(MINUTE, "done", "A-1", "1")
        status, _, changed = self.page(etag=tag, board=cache, daily=daily)
        self.assertEqual((status, changed["done"]["counts"]["tasks"]), (200, 1))
        self.assertEqual(changed, self.page()[2])

    def test_page_follows_the_shared_appearance(self):
        self.issue("A-1", "Task")
        _, tag, before = self.page()
        self.assertEqual(before["settings"]["appearance"], dict(value="system", revision=0))
        self.run_cli(self.now, "settings", "appearance", "dark")
        status, _, after = self.page(etag=tag)
        self.assertEqual((status, after["settings"]["appearance"]["value"]), (200, "dark"))
        with patch("time.time", return_value=self.now):
            self.assertNotIn("settings", web.view(self.path, "view=now", None, True)[2])

    def test_refresh_rereads_only_issues_that_changed(self):
        for key in ("A-1", "A-2"):
            self.issue(key, "Task", "More")
            self.do(HOUR, "done", key, "1")
        cache = live_board.BoardCache()
        reads = []
        read = Store.read

        def counted(store, key, *args, **options):
            reads.append(key)
            return read(store, key, *args, **options)

        with patch.object(Store, "read", counted):
            self.page(board=cache)
            self.assertEqual(sorted(reads), ["A-1", "A-2"])
            self.page(board=cache)
            self.assertEqual(len(reads), 2)
        self.do(MINUTE, "done", "A-2", "2")
        reads.clear()
        with patch.object(Store, "read", counted):
            self.page(board=cache)
        self.assertEqual(reads, ["A-2"])

    def test_work_saved_by_an_older_version_reads_the_same(self):
        self.issue("A-1", "Draft")
        self.do(MINUTE, "begin", "A-1", "tests")
        self.issue("A-2", "Review")
        self.do(MINUTE, "wait", "A-2", "1", "Choose a name", "--on", "Riley")
        expected = self.page()[2]
        self.assertEqual(expected["now"]["counts"]["working"], 1)
        self.assertEqual(expected["now"]["counts"]["needs_you"], 1)
        with self.store() as store, store.db:
            for key, body in store.db.execute("SELECT feature,body FROM summaries").fetchall():
                row = json.loads(body)
                for step in row["steps"]:
                    del step["last"]  # Not stored up to 0.5.0.
                if key == "A-2":
                    del row["requests"]  # Not stored up to 0.2.0.
                store.db.execute("UPDATE summaries SET body=? WHERE feature=?", (json.dumps(row), key))
        self.assertEqual(self.page()[2], expected)
        with (
            web.server(self.path, 0, False) as http,
            patch("dailies.storage.overview", wraps=overview) as made,
        ):
            for _ in range(3):
                self.assertEqual(self.page(daily=http.daily)[2], expected)
        self.assertEqual(made.call_count, 2)  # Once for each issue, not on every refresh.

    def test_restored_database_is_read_again(self):
        self.issue("A-1", "Task")
        self.do(HOUR, "done", "A-1", "1")
        saved = self.path.read_bytes()
        self.do(MINUTE, "reopen", "A-1", "1", "Not yet")
        cache = live_board.BoardCache()
        self.assertEqual(self.page(board=cache)[2]["done"]["total"], 0)
        self.path.write_bytes(saved)
        self.assertEqual(self.page(board=cache)[2]["done"]["total"], 1)

    def test_offline_demo_has_no_link_that_needs_the_server(self):
        from tools import demo_html

        output = self.path.parent / "demo.html"
        demo_html.build(output)
        page = output.read_text(encoding="utf-8")
        self.assertNotIn('href="/now"', page)
        data = page.split('<script id="demo-data" type="application/json">')[1].split("</script>")[0]
        self.assertTrue(json.loads(data)["rows"])

    def test_routes_over_http(self):
        with web.server(self.path, 0, False) as http:
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                for route, kind in (
                    ("/now", "text/html"),
                    ("/rethink-sans.woff2", "font/woff2"),
                    ("/fraunces-headline.woff2", "font/woff2"),
                ):
                    with closing(HTTPConnection(*http.server_address, timeout=5)) as client:
                        client.request("GET", route)
                        response = client.getresponse()
                        self.assertEqual(response.status, 200)
                        self.assertIn(kind, response.getheader("Content-Type"))
                        self.assertIn("default-src 'self'", response.getheader("Content-Security-Policy"))
                self.issue("A-1", "Task")
                with closing(HTTPConnection(*http.server_address, timeout=5)) as client:
                    client.request("GET", "/api/work?view=now", headers={"X-Dailies": "1"})
                    result = json.loads(client.getresponse().read())
                self.assertEqual((result["schema"], result["viewer"]), ("dailies.now.v1", "Riley"))
                with (
                    patch.object(live_board, "read", side_effect=KeyError("Secret title")),
                    closing(HTTPConnection(*http.server_address, timeout=5)) as client,
                ):
                    client.request("GET", "/api/work?view=now", headers={"X-Dailies": "1"})
                    response = client.getresponse()
                    message = json.loads(response.read())["error"]
                self.assertEqual(response.status, 500)
                self.assertRegex(
                    message, r"^Dailies is running, but this page failed \(KeyError, \S+ line \d+\)"
                )
                self.assertNotIn("Secret", message)
            finally:
                http.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
