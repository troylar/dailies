"""The pictures on the Now page. Every expected count, time and word is written by hand here."""

import unittest
from collections import Counter
from datetime import datetime
from unittest.mock import patch

from dailies import live_board, pictures
from dailies.tracker import IDLE

from .test_live_board import DAY, HOUR, MINUTE, BoardCase


class PictureCase(BoardCase):
    def pictures(self, query="", **options):
        status, _, page = self.page(query, **options)
        self.assertEqual(status, 200)
        return page["pictures"]

    def ago(self, at):
        return None if at is None else round((self.now - at) / 60)

    def since(self, hours):
        return "since=" + datetime.fromtimestamp(self.now - hours * HOUR).isoformat()

    def add_test(self, key, name="Check"):
        self.do(3 * DAY, "add", key, name, "--test")

    def lanes(self, **options):
        """Everybody's pieces as (issue, kind, minutes ago it started, minutes ago it ended)."""
        return {
            row["name"]: [
                (piece["key"], piece["kind"], self.ago(piece["start"]), self.ago(piece["end"]))
                for piece in row["blocks"]
            ]
            for row in self.pictures(**options)["people"]["rows"]
        }

    def feed(self, query=""):
        return [
            (entry["kind"], entry["key"], entry["done"], [who["actor"] for who in entry["who"]])
            for entry in self.pictures(query)["feed"]["entries"]
        ]


class Rings(PictureCase):
    def test_a_ring_has_one_mark_for_each_issue_and_says_what_matters_most(self):
        self.issue("GO", "Task")
        self.do(5 * MINUTE, "start", "GO", "1", "--agent", "Codex")
        self.issue("FAIL")
        self.add_test("FAIL")
        self.do(HOUR, "result", "FAIL", "1", "fail", "3 tests fail")
        self.issue("ENDED", "Task")
        self.do(HOUR, "done", "ENDED", "1")
        self.issue("LATER", "Task")
        found = self.pictures()
        self.assertEqual(
            found["projects"],
            dict(
                total=1,
                rows=[
                    dict(
                        name="Portal",
                        state="stuck",
                        text="1 stuck",
                        marks=["done", "going", "held", "rest"],
                    )
                ],
            ),
        )
        [stuck] = found["stuck"]
        self.assertEqual((stuck["key"], stuck["text"], stuck["task"]), ("FAIL", "3 tests fail", "Check"))

    def test_a_question_for_the_viewer_comes_before_work_in_progress(self):
        self.issue("GO", "Task", project="Busy")
        self.do(5 * MINUTE, "start", "GO", "1")
        self.issue("ASK", "Task", project="Asks")
        self.do(HOUR, "wait", "ASK", "1", "--on", "Riley", "Which format?", "--agent", "Codex")
        rows = self.pictures()["projects"]["rows"]
        self.assertEqual(
            [(row["name"], row["text"]) for row in rows], [("Asks", "1 question"), ("Busy", "1 working")]
        )

    def test_words(self):
        for states, text in (
            (dict(needs_you=2, stuck=1), "2 questions"),
            (dict(waiting=3, quiet=1), "3 waiting"),
            (dict(done=4), "Done"),
            (dict(done=1, tasks_done=1), "Tasks done"),
            (dict(done=1, next=1), "Next up"),
            (dict(done=1, unplanned=1), "Next up"),
            (dict(unplanned=2), "Not started"),
        ):
            self.assertEqual(pictures.say(Counter(states)), text, states)

    def test_a_big_project_shares_its_marks_and_keeps_every_kind(self):
        marks = Counter(pictures.marks(Counter(done=990, working=9, stuck=1)))
        self.assertEqual(marks, dict(done=35, going=1, held=1))
        self.assertEqual(len(pictures.marks(Counter(next=pictures.MARKS))), pictures.MARKS)

    def test_the_last_place_is_for_the_projects_that_do_not_fit(self):
        for number in range(6):
            self.issue(f"P-{number}", "Task", project=f"Project {number}")
        found = self.pictures()["projects"]
        self.assertEqual((found["total"], len(found["rows"])), (6, 6))
        self.issue("P-6", "Task", project="Project 6")
        found = self.pictures()["projects"]
        self.assertEqual((found["total"], len(found["rows"])), (7, 5))


class People(PictureCase):
    def test_work_waits_and_failures_are_drawn_where_they_happened(self):
        self.issue("A-1", "Build", "Ask", "Polish")
        self.add_test("A-1")
        self.do(3 * HOUR, "start", "A-1", "1", "--agent", "Codex")
        self.do(2 * HOUR, "done", "A-1", "1", "--agent", "Codex")
        self.do(2 * HOUR, "wait", "A-1", "2", "--on", "Priya", "Copy review", "--agent", "Codex")
        self.do(HOUR, "result", "A-1", "4", "fail", "Broken", "--agent", "Codex")
        self.do(10 * MINUTE, "start", "A-1", "3", "--agent", "Codex")
        self.assertEqual(
            self.lanes(),
            {
                "Riley": [
                    ("A-1", "worked", 180, 120),
                    ("A-1", "waiting", 120, None),
                    ("A-1", "failed", 60, 60),
                    ("A-1", "working", 10, None),
                ]
            },
        )

    def test_a_result_without_a_start_marks_its_moment_and_old_work_is_left_out(self):
        self.issue("A-1", "Old", "New")
        self.do(6 * HOUR, "done", "A-1", "1")
        self.do(4 * HOUR, "done", "A-1", "2")
        self.assertEqual(self.lanes(), {"Riley": [("A-1", "worked", 240, 240)]})

    def test_work_that_went_quiet_ends_at_its_last_allowance(self):
        self.issue("A-1", "Task")
        self.do(4 * HOUR, "start", "A-1", "1")
        self.assertEqual(self.lanes(), {"Riley": [("A-1", "worked", 240, 240 - IDLE // 60)]})

    def test_a_short_period_still_shows_five_hours_of_work(self):
        self.issue("A-1", "Task")
        self.do(4 * HOUR, "done", "A-1", "1")
        found = self.pictures(self.since(1))
        self.assertEqual(self.ago(found["people"]["since"]), 300)
        self.assertEqual(len(found["people"]["rows"][0]["blocks"]), 1)
        self.assertEqual((found["finished"]["total"], found["feed"]["entries"]), (0, []))

    def test_workflow_attempts_count_as_work(self):
        self.issue("A-1", "Code", "Test")
        self.do(3 * HOUR, "begin", "A-1", "Unit tests", "--agent", "Codex")
        self.do(2 * HOUR, "end", "A-1", "Unit tests", "failed", "--agent", "Codex")
        self.do(5 * MINUTE, "begin", "A-1", "Unit tests", "--agent", "Codex")
        self.assertEqual(
            self.lanes(), {"Riley": [("A-1", "failed", 180, 120), ("A-1", "working", 5, None)]}
        )

    def test_tool_calls_close_together_are_one_piece(self):
        self.issue("A-1", "Task")
        self.do(3 * HOUR, "session", "A-1", "start", "s1", "--agent", "Claude")
        for ago in (120, 115, 100):
            self.tool("s1", "Shell", ago * MINUTE)
        self.tool("s1", "Shell", 2 * HOUR, issue="GONE")
        self.tool("s1", "Shell", 4 * MINUTE, outcome="running")
        self.tool("s1", "Shell", MINUTE)
        self.tool("s2", "Shell", 4 * HOUR, outcome="running")
        self.assertEqual(
            self.lanes(),
            {"Riley": [("A-1", "worked", 120, 115), ("A-1", "worked", 100, 100), ("A-1", "worked", 4, 0)]},
        )

    def test_a_tool_call_names_the_assistant_when_nobody_else_is_known(self):
        self.issue("A-1", "Task")
        with patch.dict("os.environ", DAILIES_USER="Priya"):
            self.do(2 * DAY, "add", "A-1", "Another")
        self.tool("s1", "Shell", 20 * MINUTE, provider="Copilot")
        self.assertEqual(self.lanes(), {"Copilot": [("A-1", "worked", 20, 20)]})

    def test_people_working_now_come_first_and_a_long_list_is_cut(self):
        self.issue("A-1", *[f"Task {number}" for number in range(10)])
        for number in reversed(range(9)):
            with patch.dict("os.environ", DAILIES_USER=f"Person {number}"):
                self.do((number + 2) * MINUTE, "done", "A-1", str(number + 1))
        with patch.dict("os.environ", DAILIES_USER="Zoe"):
            self.do(MINUTE, "start", "A-1", "10", "--agent", "Codex")
        found = self.pictures()["people"]
        self.assertEqual((found["total"], len(found["rows"])), (10, pictures.LANES))
        self.assertEqual([row["name"] for row in found["rows"][:3]], ["Zoe", "Person 0", "Person 1"])
        self.assertEqual(
            [(row["working"], row["with"]) for row in found["rows"][:2]], [(True, "Codex"), (False, "")]
        )


class Finished(PictureCase):
    def test_bars_follow_the_local_clock(self):
        self.issue("A-1", "One", "Two", "Three")
        self.do(13 * HOUR, "done", "A-1", "1")  # 7 PM yesterday
        self.do(30 * MINUTE, "done", "A-1", "2")
        self.do(10 * MINUTE, "done", "A-1", "3")
        found = self.pictures()["finished"]
        self.assertEqual((found["step"], found["total"], len(found["bins"])), (HOUR, 3, 15))
        self.assertEqual(
            {self.ago(row["at"]): row["count"] for row in found["bins"] if row["count"]}, {780: 1, 60: 2}
        )
        self.assertEqual(self.ago(found["bins"][0]["at"]), 14 * 60)

    def test_a_day_stays_a_day_when_the_clock_changes(self):
        # New York moved its clocks forward on March 8, 2026.
        since = datetime(2026, 3, 1, 9).timestamp()
        now = datetime(2026, 3, 13, 9).timestamp()
        done = {
            "A-1": [
                dict(kind="task", at=datetime(2026, 3, 9, 0, 30).timestamp()),
                dict(kind="commit", at=now),
            ]
        }
        found = pictures.finished_by_time(done, since, now)
        self.assertEqual((found["step"], found["total"], len(found["bins"])), (DAY, 1, 13))
        self.assertEqual({datetime.fromtimestamp(row["at"]).hour for row in found["bins"]}, {0})
        self.assertEqual(found["bins"][8]["count"], 1)
        month = pictures.finished_by_time({}, datetime(2026, 2, 10).timestamp(), now)
        self.assertEqual((month["step"], len(month["bins"])), (2 * DAY, 16))


class Pulls(PictureCase):
    def test_every_open_pull_request_has_a_stage(self):
        for number, status in enumerate(
            ("draft", "open", "review", "changes", "approved", "merged", "closed")
        ):
            self.issue(f"A-{number}", "Task")
            self.do(HOUR, "pr", f"A-{number}", f"example/portal#{number + 1}", status)
        found = {row["stage"]: (row["count"], row["asked"]) for row in self.pictures()["pulls"]}
        self.assertEqual(found, dict(draft=(1, 0), review=(3, 1), approved=(1, 0), merged=(1, 0)))
        merged = self.pictures(self.since(0.5))["pulls"][-1]
        self.assertEqual((merged["label"], merged["count"]), ("Merged", 0))


class Feed(PictureCase):
    def test_one_line_says_who_is_on_it_and_what_just_finished(self):
        self.issue("A-1", "One", "Two", "Three", "Four")
        self.do(9 * HOUR, "done", "A-1", "1", "--agent", "Copilot")
        self.do(2 * HOUR, "done", "A-1", "2", "--agent", "Codex")
        self.do(HOUR, "done", "A-1", "3", "--agent", "Claude")
        self.do(5 * MINUTE, "start", "A-1", "4", "--agent", "Codex")
        self.assertEqual(
            self.feed(),
            [
                ("working", "A-1", "2 tasks finished", ["Codex"]),
                ("done", "A-1", "1 task finished", ["Copilot"]),
            ],
        )

    def test_finished_work_keeps_its_own_line_when_the_issue_went_on_later(self):
        self.issue("A-1", "One", "Two")
        self.do(9 * HOUR, "done", "A-1", "1", "--agent", "Copilot")
        self.do(5 * MINUTE, "start", "A-1", "2", "--agent", "Codex")
        self.assertEqual(
            [row[:3] for row in self.feed()], [("working", "A-1", ""), ("done", "A-1", "1 task finished")]
        )

    def test_merged_pull_requests_say_so(self):
        self.issue("A-1", "One")
        self.do(2 * HOUR, "pr", "A-1", "example/portal#7", "merged", "--agent", "Codex")
        self.assertEqual(self.feed(), [("merged", "A-1", "1 pull request merged", ["Codex"])])

    def test_work_in_progress_does_not_push_out_what_finished(self):
        for number in range(7):
            self.issue(f"GO-{number}", "Task")
            self.do((number + 1) * MINUTE, "start", f"GO-{number}", "1")
        self.issue("ENDED", "Task")
        self.do(HOUR, "done", "ENDED", "1")
        found = self.pictures()["feed"]
        self.assertEqual([row["kind"] for row in found["entries"]], ["working"] * 4 + ["done"])
        self.assertEqual((found["working"], found["more"]), (3, 0))
        with patch.object(pictures, "FEED", 2):
            found = self.pictures()["feed"]
        self.assertEqual((len(found["entries"]), found["more"]), (2, 3))


class Reading(PictureCase):
    def test_one_project_shows_only_its_own_work(self):
        self.issue("A-1", "Task")
        self.issue("B-1", "Task", project="Other")
        for key in ("A-1", "B-1"):
            self.do(HOUR, "done", key, "1")
            self.tool("s1", "Shell", 20 * MINUTE, issue=key)
        found = self.pictures("project=Other")
        self.assertEqual([row["name"] for row in found["projects"]["rows"]], ["Other"])
        self.assertEqual({row["key"] for row in found["feed"]["entries"]}, {"B-1"})
        self.assertEqual(
            {piece["key"] for row in found["people"]["rows"] for piece in row["blocks"]}, {"B-1"}
        )
        self.assertEqual(found["finished"]["total"], 1)

    def test_an_empty_workspace_has_no_pictures(self):
        self.do(DAY, "list")
        self.assertNotIn("pictures", self.page()[2])

    def test_a_refresh_replays_only_what_changed(self):
        self.issue("A-1", "Task", "Second")
        self.issue("A-2", "Task")
        for key in ("A-1", "A-2"):
            self.do(HOUR, "done", key, "1")
        cache = live_board.BoardCache()
        first = self.pictures(board=cache)
        self.do(MINUTE, "done", "A-1", "2")
        with patch("dailies.live_board.pieces", wraps=live_board.pieces) as pieces:
            second = self.pictures(board=cache)
        self.assertEqual([call.args[0].key for call in pieces.call_args_list], ["A-1"])
        self.assertEqual((first["finished"]["total"], second["finished"]["total"]), (2, 3))


if __name__ == "__main__":
    unittest.main()
