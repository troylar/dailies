"""Deterministic projection tests for terminal views, reports and state transitions."""

import io
import os
import sys
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from dailies import dashboard, display, milestone_view, policy, reports, web_activity, web_overview
from dailies.milestones import Project
from dailies.storage import Store
from dailies.tracker import IDLE, Error, Feature, flow_eta, pr_key, task_eta


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.now = 1800000000
        self.store = Store(":memory:", clock=lambda: self.now)
        self.addCleanup(self.store.db.close)
        self.write("plan", title="Invitations", project="Portal")

    def write(self, action, **data):
        self.now += 1
        return self.store.write("W", action, "Riley", user="Riley", **data)

    def snapshot(self, mode="show"):
        return reports.snapshot(self.store.read("W"), mode, self.now, {})

    def attention(self):
        cache = {}
        self.store.refresh(cache)
        return reports.attention_items(cache.values(), self.now)

    def test_portfolio_focus_matches_full_attention(self):
        template = reports.overview(self.store.read("W"), self.now)
        now = self.now + 86400
        quiet = [
            dict(template, key=f"Q{i:02}", status="ready" if i % 2 else "planning", updated=now - 86400)
            for i in reversed(range(30))
        ]
        rows = [
            *quiet,
            dict(template, key="Routine", updated=now, change_at=now - 90000),
            dict(
                template,
                key="Review",
                prs=[
                    dict(ref="demo/web#22", status="review", transitions=[[now, "review"]]),
                    dict(ref="demo/web#23", status="changes", transitions=[[now, "changes"]]),
                ],
            ),
            dict(template, key="Blocked", signals=[("blocked", "Fix build", now)]),
            dict(
                template,
                key="Session",
                sessions=[dict(status="handoff", session="demo", reason="Next", last=now)],
            ),
            dict(template, key="Gate", gate=dict(prs=[], hold="Confirm policy")),
            dict(template, key="Step", steps=[dict(lane="CI", name="Build", expires=now - 1)]),
            dict(template, key="Wait", delivery=dict(waiting=dict(reason="Check", at=now), next="Review")),
            dict(
                template,
                key="Delivery",
                status="delivery pending",
                delivery=dict(waiting=None, next="Ship", since=now),
            ),
        ]
        for clock in (now - 1, now, now + 86400):
            first = {}
            for item in reports.attention_items(rows, clock, include_title=True):
                first.setdefault(item["key"], item)
            expected = list(first.values())[: web_overview.MAX_ITEMS]
            actual = web_overview.portfolio_data(rows, "", clock, None, None)["focus"]
            self.assertEqual(actual, expected)
        self.assertEqual(len(reports.attention_items(quiet, now)), 30)
        self.assertEqual(len(list(reports.focus_candidates(quiet, now, 12))), 12)
        self.assertFalse(list(reports.focus_candidates(quiet, now - 1, 12)))

    def test_task_estimates_and_plain_countdown(self):
        for i in range(1, 5):
            self.write("add", name=f"Step {i}")
            self.write("start", id=i)
            self.now += 10
            self.write("done", id=i)
        self.assertEqual(task_eta(self.store.read("W"), self.now), ("Finished", None))
        self.write("add", name="Mail")
        self.write("add", name="Verify")
        self.assertIn("If uninterrupted", "\n".join(display.lines(self.snapshot(), "show", 80)))
        self.write("start", id=5)
        self.write("start", id=6)
        self.assertEqual(task_eta(self.store.read("W"), self.now)[0], "Parallel work")
        self.write("pause", id=6)
        self.now += 22
        self.assertEqual(task_eta(self.store.read("W"), self.now)[0], "Past range")
        self.now += IDLE
        self.assertEqual(self.attention()[0]["kind"], "stale")

    def test_wait_timer_and_idle_status(self):
        self.now += 86401
        self.assertEqual(self.attention()[0]["kind"], "idle")
        self.write("add", name="Copy")
        self.write("wait", id=1, detail="Review")
        self.assertEqual(self.attention()[0]["kind"], "waiting")
        self.now += 5
        self.write("start", id=1)
        self.assertEqual(self.snapshot()["times"]["wait_only"], 6)
        self.write("stages", names=["build", "release"])
        self.write("stage", name="build", wait="Missing runner")
        self.now += 5
        data = self.snapshot("delivery")
        self.assertEqual(data["times"]["stage_wait"], 5)
        self.assertIn("Missing runner", "\n".join(dashboard.other(data, "delivery", 84)))
        self.assertIn("Missing runner", self.attention()[0]["text"])
        self.write("stage", name="build", resume=True)
        self.assertIsNone(self.snapshot("delivery")["delivery"]["waiting"])

    def test_command_heartbeat_expiry_and_retry(self):
        step = dict(name="tests", lane="ci")
        self.write("begin", wrapped=True, **step)
        started = self.now
        self.now += 299
        self.write("pulse", token=started, **step)
        last = self.now
        cache = {}
        self.store.refresh(cache)
        self.now += 900
        self.assertFalse(self.snapshot()["steps"][0]["stale"])
        with self.assertRaisesRegex(Error, "Wait for"):
            self.store.write("W", "end", "Riley", user="Riley", outcome="stopped", **step)
        self.now += 1
        flow = self.store.read("W").flows["ci"]
        self.assertTrue(flow.stale(self.now))
        self.assertEqual(flow.intervals(self.now), [(started, last + 900)])
        self.assertEqual(self.attention()[0]["kind"], "stale")
        notice = self.attention()[0]
        self.assertEqual((notice["since"], notice["seconds"]), (last, 901))
        self.assertEqual(reports.choose(cache, True, self.now), [])
        cached = reports.choose(cache, False, self.now)[0]["steps"][0]
        self.assertEqual(cached, self.snapshot()["steps"][0])
        row = web_activity.attempt_rows(flow, False, started, self.now)[0]
        self.assertEqual((row["outcome"], row["seconds"]), ("stale", 1200))
        self.write("end", outcome="stopped", **step)
        self.assertEqual(self.store.read("W").flows["ci"].attempts[0]["seconds"], 1200)
        self.write("begin", wrapped=True, **step)
        with self.assertRaisesRegex(Error, "replaced"):
            self.write("end", token=started, outcome="ok", **step)
        self.assertFalse(self.snapshot()["steps"][0]["stale"])

    def test_parallel_timers_keep_their_own_deadlines(self):
        self.write("add", name="Review")
        self.write("start", id=1)
        started = self.now
        self.now += IDLE
        self.write("start", id=1)
        expires = self.now + IDLE
        self.write("begin", lane="build", name="check")
        self.write("pulse", lane="build", name="check")
        last = self.now
        self.now += IDLE
        self.write("begin", lane="deploy", name="smoke")
        issue = self.snapshot()
        self.assertEqual(issue["status"], "stale")
        self.assertEqual(issue["working"], ["smoke"])
        self.assertEqual(issue["tasks"][0]["started"], started)
        text = "\n".join(display.lines(issue, "show", 100))
        fmt = "%Y-%m-%d %H:%M:%S"
        self.assertIn("Timer expired " + display.clock(expires, fmt), text)
        self.assertIn("STALE · last report " + display.clock(last, fmt), text)
        self.assertIn("smoke", text)

    def test_manual_and_historical_step_deadlines(self):
        self.write("begin", name="review", lane="manual")
        self.now += 901
        self.assertFalse(self.snapshot()["steps"][0]["stale"])
        cache = {}
        self.store.refresh(cache)
        cache["W"]["steps"][0].pop("last", None)
        notice = reports.attention_items(cache.values(), self.now + IDLE)[0]
        self.assertEqual(notice["since"], self.now - 901)
        historical = self.store.read("W").events
        historical[-1].pop("idle_seconds", None)
        historical[-1]["wrapped"] = True
        flow = Feature(historical).flows["manual"]
        self.assertFalse(flow.stale(self.now))
        self.assertTrue(flow.stale(self.now + IDLE))

    def test_expired_wrapped_command_and_retries(self):
        step = dict(name="test", lane="factory")
        self.write("flow", names=["test"], lane="factory")
        self.write("begin", wrapped=True, **step)
        self.now += IDLE + 1
        flow = self.store.read("W").flows["factory"]
        self.assertEqual(flow_eta(flow, "factory", self.now, {}), ("Stale timer", None))
        self.assertIn("STALE", display.ribbon(self.snapshot("activity")["flows"][0]))
        self.assertEqual(self.attention()[0]["kind"], "stale")
        self.write("end", outcome="stopped", **step)
        for _ in range(2):
            self.write("begin", **step)
            self.write("end", outcome="failed", **step)
        flow = self.store.read("W").flows["factory"]
        self.assertEqual(flow_eta(flow, "factory", self.now, {}), ("On hold", None))
        self.assertIn("failed ×2", self.snapshot()["blocked"][0])
        self.assertIn("✗", dashboard.event(self.store.read("W").events[-1], 70))

    def test_duplicate_group_reopen_and_nested_start(self):
        self.write("add", name="Email")
        self.write("drop", id=1, detail="Superseded")
        self.write("add", name="Copy", milestone="Email")
        with self.assertRaisesRegex(Error, "Duplicate"):
            self.write("reopen", id=1)
        self.write("add", name="Write", parent=3)
        self.write("add", name="Test", parent=3)
        self.write("done", id=4)
        with self.assertRaisesRegex(Error, "start W 5"):
            self.write("start", id=2)
        self.write("done", id=5)
        with self.assertRaisesRegex(Error, "calculated"):
            self.write("start", id=2)
        self.assertEqual(self.snapshot()["total"], 2)

    def test_deep_tree_and_dropped_rows(self):
        self.write("add", name="Obsolete")
        self.write("drop", id=1, detail="Deferred")
        self.write("add", name="Mail")
        for i in range(2, 32):
            self.write("add", name=f"Child {i}", parent=i)
        self.write("wait", id=32, detail="Test inbox")
        data = self.snapshot()
        self.assertIn("…", "\n".join(dashboard.task_rows(data, 42)))
        self.assertNotIn("Obsolete", "\n".join(display.lines(data, "show", 80)))
        self.assertIn("Test inbox", "\n".join(dashboard.brief(data, 60, 24)))
        self.assertIn("Test inbox", "\n".join(dashboard.details(data, 120, 24)))

    def test_dashboard_empty_states_and_plain_legacy_rows(self):
        data = self.snapshot()
        self.assertIn("No task history", "\n".join(dashboard.brief(data, 60, 24)))
        self.assertIn("begin W", "\n".join(dashboard.other(self.snapshot("activity"), "activity", 72)))
        self.assertEqual(list(dashboard.other(data, "unavailable", 72)), [])
        legacy = dict(data, users=[], times={}, sessions=[])
        text = "\n".join(display.lines(legacy, "sessions", 72))
        self.assertNotIn("People", text)
        self.assertNotIn("Untracked", text)
        flow = dict(steps=[], current={}, lane="base", eta=None, reason="Unplanned")
        self.assertEqual(len(list(dashboard.workflow(flow, 30))), 1)
        self.write("flow", lane="main", names=[f"Step {i}" for i in range(24)])
        rows = list(dashboard.workflow(self.snapshot()["flows"][0], 25))
        self.assertIn("0 of 24", rows[1])

    def test_team_review_changes_in_dashboard_and_after_release(self):
        rules = policy.select(Path(__file__).resolve().parents[1] / "examples" / "teams.yaml", "web")

        def write(action, **data):
            self.now += 1
            self.store.write("P", action, "Riley", **data)

        write("plan", title="Publish", profile=rules)
        write("stage", name="build")
        pr = dict(ref="org/web#14", head="d" * 40)
        write("pr", status="open", **pr)
        for key, rule in rules["review"]["checks"].items():
            write("review", check=key, outcome="pass", source=rule["source"], detail="tested", **pr)
        write("stage", name="review")
        write("stage", name="release")
        write("pr", status="changes", **pr)
        first = self.now
        self.now += 3600
        write("pr", title="Edited title", **pr)
        item = self.attention()[0]
        self.assertEqual(item["since"], first)
        self.assertGreaterEqual(item["seconds"], 3600)
        view = reports.snapshot(self.store.read("P"), "delivery", self.now, {})
        self.assertIn("Blocked · changes requested", "\n".join(dashboard.other(view, "delivery", 84)))
        write("pr", status="approved", **pr)
        self.assertEqual(self.attention(), [])
        resolved = reports.snapshot(self.store.read("P"), "delivery", self.now, {})
        self.assertNotIn("Blocked", "\n".join(dashboard.other(resolved, "delivery", 84)))

    def test_distinct_approved_plans_with_the_same_revision(self):
        self.write("add", name="Mail")
        p = Project(self.store, "Portal")
        other = Store(":memory:", clock=self.store.clock)
        with closing(other.db):
            self.store.db.backup(other.db)
            q = Project(other, "Portal")
            for project, uid in ((p, "early"), (q, "late")):
                doc = project.run("export")
                doc["milestones"] = [dict(id=uid, name=uid, goal="Ready", tasks={"W": [1]})]
                project.run("draft", document=doc)
                project.run("apply", draft="v1")
            with self.assertRaisesRegex(Error, "stale base"):
                q.run("draft", document=p.run("export"))
            self.assertEqual(q.run()["milestones"][0]["id"], "late")
            with self.assertRaisesRegex(policy.ConfigError, "Already applied"):
                p.run("diff", draft="v1")
            doc = p.run("export")
            doc["milestones"][0]["name"] = "Renamed"
            output = io.StringIO()
            with redirect_stdout(output):
                milestone_view.snapshot(p.run("draft", document=doc))
            self.assertIn("previously early", output.getvalue())

    def test_project_empty_then_edited(self):
        project = Project(self.store, "Portal")
        rows, _ = milestone_view.screen(project.run(), 80, 20)
        self.assertIn("No tasks assigned", "\n".join(rows))
        out = io.StringIO()
        with redirect_stdout(out):
            milestone_view.snapshot(project.run())
        self.assertIn("No milestones", out.getvalue())
        self.assertEqual(project.run()["at"], self.now)

    def test_unattributed_pr_and_chart_vertical_segments(self):
        self.write("pr", ref="internal:17", status="draft")
        prs = reports.pulls([self.snapshot()], self.now)
        self.assertEqual(pr_key("internal:17"), "internal:17")
        self.assertIn("internal:17", "\n".join(dashboard.prs_page(prs, 64)))
        chart = dashboard.chart([(0, 0, 9), (0, 0, 9), (1, 9, 9)], 2, 60, 6)
        self.assertIn("│", "\n".join(chart))


class TerminalTests(unittest.TestCase):
    def test_keyboard_and_no_redraw(self):
        rows = [{"key": "W"}, {"key": "Z"}]
        for key, expected in [(b"j", 4), (b"k", 2), (b"g", 0), (b"G", 10), (b"x", 3)]:
            self.assertEqual(display.navigate(key, rows, "W", "show", 3, 10), ("W", "show", expected))
        self.assertEqual(display.navigate(b"\t", rows, "W", "show", 3, 10), ("Z", "show", 0))
        for key, expected in [(b"j", (0, 2)), (b"k", (0, 0)), (b"\x1b[D", (-1, 0)), (b"x", (0, 1))]:
            self.assertEqual(milestone_view.navigate(key, 0, 1), expected)
        stream = Mock()
        display.draw_updates([], stream)
        stream.write.assert_not_called()
        display.draw_updates(["line", "2"], stream)
        stream.write.assert_called_once_with("line2")

    def test_portfolio_window_matches_full_output(self):
        empty = display.board_window([], 0, 0, 2)
        self.assertIn("No matching work", empty[0][-1])
        store = Store(":memory:")
        with closing(store.db):
            for key in ("A", "B", "C"):
                store.write(key, "plan", "Sam", title="Demo")
                store.write(key, "add", "Sam", name="Draft")
            cache = {}
            store.refresh(cache)
            items = list(cache.values())
            complete = list(display.board(items, 0))
            page, offset, count = display.board_window(items, 0, 99, 3)
            self.assertEqual(page, complete[-3:])
            self.assertEqual((offset, count), (len(complete) - 3, len(complete)))

    def test_colors_and_unicode_truncation(self):
        with patch.dict(os.environ), patch.object(sys.stdout, "isatty", return_value=True):
            os.environ.pop("NO_COLOR", None)
            for line in ("─", "▶ Task", "! Blocked", "✓ Task", "FINISHED", "Ordinary"):
                self.assertEqual(dashboard.ESC.sub("", display.color(line)), line)
        self.assertEqual(display.fit("完成 Test", 4), "完…")
        self.assertEqual(display.fit("e\u0301", 5), "e\u0301")
