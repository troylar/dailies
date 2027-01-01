"""Today's lanes: what is drawn solid, what fades and what waits. Expected results are written by hand."""

import unittest
from types import SimpleNamespace

from dailies import day, live_board, projects, status_updates, web
from tests.test_live_board import HOUR, MINUTE, PORTAL, BoardCase

NOON = 12 * HOUR


def piece(start, end=None, **more) -> dict:
    return dict(start=start, end=end, name="Task", signs=[], own=True, failed=False, **more)


class Segments(BoardCase):
    def test_work_is_solid_only_between_reports_that_are_close(self):
        cut, live = day.segments(piece(0, 2 * HOUR, signs_at=None), [20 * MINUTE], NOON)
        self.assertEqual(cut, [[0, 1200, "work"], [1200, 7200, "gap"]])
        self.assertFalse(live)

    def test_an_end_somebody_else_reported_is_worked_out_and_fades(self):
        closed = piece(0, 600)
        closed["own"] = False
        self.assertEqual(day.segments(closed, [300], NOON)[0], [[0, 300, "work"], [300, 600, "gap"]])

    def test_silence_on_open_work_never_reaches_now(self):
        cut, live = day.segments(piece(0), [300], NOON)
        self.assertFalse(live)
        self.assertEqual(cut, [[0, 300, "work"], [300, 300 + day.TAIL, "gap"]])

    def test_work_heard_of_just_now_reaches_now(self):
        cut, live = day.segments(piece(NOON - 600), [NOON - 60], NOON)
        self.assertTrue(live)
        self.assertEqual([part[2] for part in cut], ["now", "now"])
        self.assertEqual(cut[-1][1], NOON)

    def test_a_timed_step_goes_on_for_its_own_allowance(self):
        step = piece(NOON - HOUR, step=True, allowance=2 * MINUTE)
        self.assertFalse(day.segments(step, [], NOON)[1])
        step["allowance"] = 20 * MINUTE
        step["start"] = NOON - 15 * MINUTE
        self.assertTrue(day.segments(step, [], NOON)[1])

    def test_a_tool_call_is_drawn_as_recorded(self):
        self.assertEqual(day.segments(piece(0, 90, tool=True), [], NOON), ([[0, 90, "work"]], False))
        self.assertEqual(day.segments(piece(0, tool=True), [], 90), ([[0, 90, "work"]], True))

    def test_touching_segments_join_but_fades_stay_apart(self):
        parts = [[0, 5, "work"], [5, 9, "work"], [9, 12, "gap"], [12, 15, "gap"]]
        self.assertEqual(day.joined(parts), [[0, 9, "work"], [9, 12, "gap"], [12, 15, "gap"]])

    def test_the_last_word_ignores_other_times(self):
        self.assertEqual(day.heard(piece(100, 500), [50, 300, 900]), 500)
        theirs = piece(100, 500)
        theirs["own"] = False
        self.assertEqual(day.heard(theirs, [300]), 300)

    def test_no_estimate_without_a_task_or_history(self):
        self.assertIsNone(day.estimate(dict(tasks={}, history=[]), piece(0), NOON))


class Edges(unittest.TestCase):
    def test_a_report_that_names_nobody_makes_no_lane(self):
        feature = SimpleNamespace(
            events=[dict(kind="note", at=1.0)], tasks={}, leaves=lambda: [], paused=False
        )
        self.assertEqual(day.facts(feature)["lanes"], {})

    def test_a_paused_issue_and_an_old_wait_leave_nothing_to_draw(self):
        mine = day.lane()
        mine["work"].append(piece(100))
        mine["waits"].append(dict(start=10, end=20, on="CI", reason="", name="Task", task=1))
        self.assertIsNone(day.draw(dict(paused=True), ("Riley", "Ada"), mine, "Riley", 3 * 86400))

    def test_a_wait_that_ended_today_with_no_work_is_not_a_lane(self):
        mine = day.lane()
        now = 3 * 86400 + NOON
        mine["waits"].append(dict(start=now - 60, end=now - 30, on="CI", reason="", name="Task", task=1))
        self.assertIsNone(day.draw(dict(paused=False), ("Riley", "Ada"), mine, "Riley", now))


class Today(BoardCase):
    def read(self, query="", status=200):
        with self.at_now():
            found, _, data = web.view(self.path, "view=project&project=Portal" + query, None, False)
        self.assertEqual(found, status, data)
        return data["day"] if status == 200 else data

    def at_now(self):
        from unittest.mock import patch

        return patch("time.time", return_value=self.now)

    def lanes(self, found):
        rows = [*found["asks"], *(row for group in found["groups"] for row in group["lanes"])]
        return {(row["key"], row["actor"]): row for row in rows}

    def work(self):
        """One lane in every state, on a morning that is now 8:00."""
        for key, title in (("A-1", "Asks"), ("B-1", "Works"), ("C-1", "Waits"), ("D-1", "Failed")):
            self.issue(key, "One", "Two", title=title)
        self.issue("E-1", "One", "Two", title="Quiet")
        self.issue("F-1", "One", title="Finished")
        self.do(HOUR, "start", "A-1", "1", "--agent", "Ada")
        self.do(50 * MINUTE, "wait", "A-1", "1", "--on", "Riley", "Keep it?", "--agent", "Ada")
        self.do(20 * MINUTE, "start", "B-1", "1", "--agent", "Bo")
        self.do(2 * MINUTE, "start", "B-1", "2", "--agent", "Bo")
        self.do(HOUR, "start", "C-1", "1", "--agent", "Cy")
        self.do(30 * MINUTE, "wait", "C-1", "1", "--on", "CI", "Build is running", "--agent", "Cy")
        self.do(HOUR, "begin", "D-1", "tests", "--agent", "Di")
        self.do(40 * MINUTE, "end", "D-1", "tests", "failed", "Tests failed", "--agent", "Di")
        self.do(3 * HOUR, "start", "E-1", "1", "--agent", "Ed")
        self.do(HOUR, "start", "F-1", "1", "--agent", "Fy")
        self.do(30 * MINUTE, "done", "F-1", "1", "--agent", "Fy")

    def test_each_lane_says_where_it_stands(self):
        self.work()
        found = self.read()
        states = {key: row["state"] for key, row in self.lanes(found).items()}
        self.assertEqual(
            states,
            {
                ("A-1", "Ada"): "needs",
                ("B-1", "Bo"): "working",
                ("C-1", "Cy"): "waiting",
                ("D-1", "Di"): "stuck",
                ("E-1", "Ed"): "quiet",
                ("F-1", "Fy"): "done",
            },
        )
        self.assertEqual(found["counts"], dict(everyone=6, needs=1, quiet=1, agents=6, working=1))
        lanes = self.lanes(found)
        self.assertEqual(lanes["A-1", "Ada"]["ask"]["question"], "Keep it?")
        self.assertEqual(lanes["A-1", "Ada"]["bars"][-1][2], "ask")
        self.assertEqual(lanes["C-1", "Cy"]["bars"][-1][2], "wait")
        self.assertEqual(lanes["D-1", "Di"]["text"], "Tests failed")
        self.assertEqual(lanes["F-1", "Fy"]["text"], "Finished One")

    def test_stuck_work_comes_before_work_that_goes_on(self):
        self.work()
        self.assertEqual([group["key"] for group in self.read()["groups"]][:2], ["D-1", "B-1"])

    def test_silent_work_fades_and_stops_short_of_now(self):
        self.work()
        quiet = self.lanes(self.read())["E-1", "Ed"]
        start, end, kind = quiet["bars"][-1]
        self.assertEqual(kind, "gap")
        self.assertLess(end, self.now)

    def test_filters_and_pages(self):
        self.work()
        self.assertEqual([row["actor"] for row in self.read("&who=needs")["asks"]], ["Ada"])
        self.assertEqual(list(self.lanes(self.read("&who=quiet"))), [("E-1", "Ed")])
        self.assertEqual(len(self.lanes(self.read("&who=agents"))), 6)
        self.assertEqual(self.read("&who=nobody", status=400)["error"], "Unknown filter.")
        self.assertEqual(self.read("&lanes=many", status=400)["error"], "Invalid page.")

    def test_time_ahead_comes_from_finished_tasks_on_the_issue(self):
        self.issue("A-1", "One", "Two", "Three", "Four", "Five")
        for number in range(1, 5):
            self.do((6 - number) * HOUR, "start", "A-1", str(number), "--agent", "Ada")
            self.do((6 - number) * HOUR - 10 * MINUTE, "done", "A-1", str(number), "--agent", "Ada")
        self.do(MINUTE, "start", "A-1", "5", "--agent", "Ada")
        low, high = self.lanes(self.read())["A-1", "Ada"]["eta"]
        self.assertLessEqual(low, high)
        self.assertGreater(high, 0)

    def test_more_lanes_than_a_page_are_counted_and_sent_on_request(self):
        for number in range(day.LANES + 5):
            key = f"A-{number}"
            self.issue(key, "One")
            self.do(MINUTE, "start", key, "1", "--agent", "Ada")
        first = self.read()
        self.assertEqual(first["more"], dict(issues=5, lanes=5, shown=day.LANES))
        self.assertEqual(self.read(f"&lanes={day.LANES + 50}")["more"]["lanes"], 0)

    def test_steps_holds_commits_and_pull_requests(self):
        self.issue("A-1", "One")
        self.do(HOUR, "start", "A-1", "1", "--agent", "Ada")
        self.do(50 * MINUTE, "pause", "A-1", "--agent", "Ada")
        self.do(40 * MINUTE, "resume", "A-1", "--agent", "Ada")
        self.do(30 * MINUTE, "done", "A-1", "1", "--agent", "Ada")
        self.do(25 * MINUTE, "begin", "A-1", "build", "--agent", "Bo")
        self.do(20 * MINUTE, "pulse", "A-1", "build", "--agent", "Bo")
        self.do(15 * MINUTE, "end", "A-1", "build", "failed", "--agent", "Bo")
        self.do(10 * MINUTE, "pr", "A-1", "example/portal#7", "merged", "--agent", "Cy")
        with self.store() as store:
            projects.link(store, "Portal", "Riley", PORTAL, None)
            store.clock = lambda: self.now - 5 * MINUTE
            name = "a" * 40
            status_updates.apply(
                store,
                dict(
                    version=status_updates.VERSION,
                    id=status_updates.commit_identity(PORTAL, name),
                    kind="commit",
                    source="git",
                    actor="Di",
                    issue_key="A-1",
                    repository=PORTAL,
                    happened_at=status_updates.utc(self.now - 5 * MINUTE),
                    data=dict(commit=name, subject="Keep the choice"),
                ),
                "Riley",
            )
        lanes = self.lanes(self.read())
        self.assertEqual(lanes["A-1", "Bo"]["state"], "stuck")
        self.assertEqual(lanes["A-1", "Cy"]["marks"][0][1], "merged")
        self.assertIn("reported", lanes["A-1", "Cy"]["marks"][0][2])
        self.assertEqual(lanes["A-1", "Di"]["marks"][0][1], "commit")

    def test_now_leaves_finished_lanes_to_the_finished_part(self):
        self.work()
        with self.at_now():
            _, _, data = web.view(self.path, "view=now&project=&since=overnight", None, False)
        self.assertNotIn(("F-1", "Fy"), self.lanes(data["day"]))
        self.assertIn(("B-1", "Bo"), self.lanes(data["day"]))

    def now_page(self, query=""):
        with self.at_now():
            _, _, data = web.view(self.path, "view=now&project=&since=overnight" + query, None, False)
        return data

    def test_now_counts_every_lane_and_puts_waiting_before_working(self):
        self.work()
        found = self.now_page()["day"]
        self.assertEqual([group["key"] for group in found["groups"]][:3], ["D-1", "C-1", "B-1"])
        self.assertEqual(
            sorted((state, count) for state, count, _ in found["tally"]),
            [("quiet", 1), ("stuck", 1), ("waiting", 1), ("working", 1)],
        )
        self.assertEqual(found["failing"], ["D-1"])
        # A question stands in the yellow block, so no waiting lane repeats it.
        self.assertNotIn("A-1", [group["key"] for group in found["groups"]])

    def test_only_a_page_that_asks_for_every_question_gets_more_than_the_oldest(self):
        for number in range(live_board.NOW_ITEMS + 5):
            key = f"Q-{number}"
            self.issue(key, "One")
            self.do(HOUR - number, "start", key, "1", "--agent", "Ada")
            self.do(MINUTE - 1, "wait", key, "1", "--on", "Riley", "Keep it?", "--agent", "Ada")
        first = self.now_page()["now"]
        self.assertEqual(len(first["needs_you"]), live_board.NOW_ITEMS)
        self.assertEqual(first["counts"]["needs_you"], live_board.NOW_ITEMS + 5)
        every = self.now_page("&who=every")
        self.assertEqual(len(every["now"]["needs_you"]), live_board.NOW_ITEMS + 5)
        self.assertEqual(every["day"]["who"], "")

    def test_each_state_keeps_some_rows_and_newly_stuck_work_is_never_cut(self):
        def group(key, state, heard=0):
            return dict(key=key, lanes=[dict(state=state, heard=heard)], count=1)

        groups = [group(f"S-{n}", "stuck") for n in range(9)] + [group("S-new", "stuck", 9000)]
        groups += [group(f"W-{n}", "working") for n in range(9)]
        kept = [item["key"] for item in day.share(groups, 8, 9000)]
        self.assertIn("S-new", kept)
        self.assertEqual([key for key in kept if key.startswith("W")], ["W-0", "W-1"])
        # Room no state asked for goes to the most urgent rows that were cut.
        self.assertEqual(len(day.share(groups[:9], 8, 9000)), 8)

    def test_a_day_with_no_work_has_no_lanes(self):
        self.issue("A-1", "One")
        self.do(2 * 86400, "start", "A-1", "1")
        self.do(2 * 86400 - MINUTE, "done", "A-1", "1")
        found = self.read()
        self.assertEqual((found["counts"]["everyone"], found["groups"], found["heard"]), (0, [], None))

    def test_a_paused_issue_shows_no_open_work(self):
        self.issue("A-1", "One")
        self.do(HOUR, "start", "A-1", "1", "--agent", "Ada")
        self.do(30 * MINUTE, "pause", "A-1", "--agent", "Ada")
        self.assertEqual(self.lanes(self.read())["A-1", "Ada"]["state"], "done")

    def test_a_pause_is_not_drawn_as_work_on_a_step(self):
        self.issue("A-1", "One")
        self.do(HOUR, "begin", "A-1", "build", "--agent", "Ada")
        self.do(50 * MINUTE, "pause", "A-1", "--agent", "Ada")
        self.do(10 * MINUTE, "resume", "A-1", "--agent", "Ada")
        self.do(2 * MINUTE, "end", "A-1", "build", "ok", "--agent", "Ada")
        bars = self.lanes(self.read())["A-1", "Ada"]["bars"]
        paused = self.now - 30 * MINUTE
        self.assertEqual([kind for start, end, kind in bars if start < paused < end and kind != "gap"], [])
        self.assertTrue(any(end == self.now - 2 * MINUTE and kind == "work" for _, end, kind in bars))

    def test_an_issue_with_only_a_tool_call_today_is_on_today(self):
        self.issue("A-1", "One")
        self.tool("s1", "Shell", 10 * MINUTE, provider="Claude")
        self.assertIn(("A-1", "Claude"), self.lanes(self.read()))

    def test_a_task_that_failed_is_stuck_until_newer_work_starts(self):
        self.do(3 * 86400, "plan", "A-1", "Title", "--project", "Portal")
        self.do(3 * 86400, "add", "A-1", "One", "--test")
        self.do(HOUR, "start", "A-1", "1", "--agent", "Ada")
        self.do(50 * MINUTE, "result", "A-1", "1", "fail", "Two tests failed", "--agent", "Ada")
        lane = self.lanes(self.read())["A-1", "Ada"]
        self.assertEqual((lane["state"], lane["text"]), ("stuck", "Two tests failed"))
        self.do(MINUTE, "start", "A-1", "1", "--agent", "Ada")
        self.assertEqual(self.lanes(self.read())["A-1", "Ada"]["state"], "working")

    def test_a_tool_call_in_progress_counts_as_work_now(self):
        self.issue("A-1", "One")
        self.do(HOUR, "start", "A-1", "1", "--agent", "Claude")
        self.do(50 * MINUTE, "done", "A-1", "1", "--agent", "Claude")
        self.tool("s1", "Shell", MINUTE, outcome="running", provider="Claude")
        lane = self.lanes(self.read())["A-1", "Claude"]
        self.assertEqual((lane["state"], lane["bars"][-1][1]), ("working", self.now))

    def tool(self, *args, **options):
        from tests.test_live_board import Requests

        Requests.tool(self, *args, **options)
