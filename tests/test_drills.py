"""The pages behind a picture, and what the pictures add to the list pages. Expectations are written by hand."""

import unittest
from unittest.mock import patch

from dailies import live_board, pictures
from dailies.storage import Store

from .test_live_board import DAY, HOUR, MINUTE
from .test_pages import PagesCase


class DrillCase(PagesCase):
    def rows(self, query):
        """Give each issue of a page as its key, its tasks and its blocks."""
        return {
            row["key"]: (row["done"], row["total"], [kind for kind, _ in row["blocks"]])
            for group in self.ask(query)["groups"]
            for row in group["rows"]
        }

    def refused(self, query):
        return self.ask(query, status=400)["error"]

    def entries(self, query):
        return [
            (entry["kind"], entry["key"], [line["done"] for line in entry["lines"]])
            for entry in self.ask(query)["pictures"]["feed"]["entries"]
        ]


class Strips(DrillCase):
    def test_an_issue_has_one_block_for_each_task_and_somebody_to_ask(self):
        self.issue("A-1", "Plan it", "Build it", "Ask about it", "Check it", "Ship it", "Group")
        self.do(3 * HOUR, "start", "A-1", "2")
        self.do(2 * HOUR, "done", "A-1", "1")
        self.do(HOUR, "wait", "A-1", "3", "Vendor reply", "--on", "Priya")
        self.do(5 * MINUTE, "start", "A-1", "4")
        [row] = self.ask("view=project&project=Portal")["groups"][0]["rows"]
        self.assertEqual(
            row["blocks"],
            [
                ["done", "Plan it"],
                ["quiet", "Build it"],
                ["asked", "Ask about it"],
                ["going", "Check it"],
                ["rest", "Ship it"],
                ["rest", "Group"],
            ],
        )
        self.assertEqual((row["owner"], row["done"], row["total"]), ("Riley", 1, 6))

    def test_many_tasks_share_the_blocks_and_every_kind_stays(self):
        tasks = [dict(status="done", since=0, name="x")] * 98
        tasks += [dict(status="failed", since=0, name="x"), dict(status="todo", since=0, name="x")]
        found = pictures.strip(tasks, 0)
        self.assertEqual(found, [["done", ""]] * 35 + [["held", ""], ["rest", ""]])
        self.assertEqual(len(pictures.strip(tasks[: pictures.MARKS], 0)), pictures.MARKS)

    def test_only_a_changed_issue_is_read_again(self):
        for key in ("A-1", "A-2"):
            self.issue(key, "Task")
        cache = live_board.BoardCache()
        self.ask("view=project&project=Portal", board=cache)
        self.do(MINUTE, "done", "A-1", "1")
        with patch("dailies.storage.Store.read", autospec=True, side_effect=Store.read) as read:
            self.ask("view=project&project=Portal", board=cache)
        self.assertEqual({call.args[1] for call in read.call_args_list}, {"A-1"})


class Lists(DrillCase):
    def test_a_project_ring_uses_the_words_of_now(self):
        self.one_of_each()
        found = {
            row["name"]: (row["marks"], row["say"])
            for group in self.ask("view=projects")["groups"]
            for row in group["rows"]
        }
        self.assertEqual(
            found,
            {
                "Portal": (["done", "going", "held"] + ["rest"] * 5, "1 question"),
                "Billing": (["held"], "1 stuck"),
            },
        )

    def test_a_ring_counts_every_question_and_marks_work_that_awaits_delivery(self):
        self.issue("A-1", "One", "Two")
        for task in "12":
            self.do(HOUR, "wait", "A-1", task, f"Ship part {task}?", "--on", "Riley")
        self.issue("A-2", "Three")
        self.do(HOUR, "done", "A-2", "1")
        [row] = self.ask("view=projects")["groups"][0]["rows"]
        self.assertEqual((row["marks"], row["say"]), (["ended", "held"], "2 questions"))
        found = {
            row["name"]: row["marks"]
            for group in self.ask("view=people")["groups"]
            for row in group["rows"]
        }
        self.assertEqual(found["Riley"], ["ended", "held"])

    def test_a_person_ring_has_a_mark_for_each_issue_they_are_on(self):
        self.one_of_each()
        page = self.ask("view=people")
        found = {row["name"]: row["marks"] for group in page["groups"] for row in group["rows"]}
        self.assertEqual(found["Codex"], ["held"])
        self.assertEqual(found["Riley"], ["done", "going", "held", "held"] + ["rest"] * 5)
        self.assertEqual([row["name"] for row in page["pictures"]["people"]["rows"]], ["Riley"])

    def test_a_project_page_has_its_questions_its_feed_and_its_people(self):
        self.one_of_each()
        found = self.ask("view=project&project=Portal")["pictures"]
        self.assertEqual([row["question"] for row in found["needs_you"]], ["Which format?"])
        self.assertEqual(found["stuck"], [])
        self.assertEqual({entry["key"] for entry in found["feed"]["entries"]}, {"ASK", "WORK", "HOLD"})
        [stuck] = self.ask("view=project&project=Billing")["pictures"]["stuck"]
        self.assertEqual((stuck["key"], stuck["text"]), ("STUCK", "Two tests fail"))


class Person(DrillCase):
    def setUp(self):
        super().setUp()
        self.issue("A-1", "One", "Two")
        self.do(3 * HOUR, "done", "A-1", "1", "--agent", "Codex")
        self.do(5 * MINUTE, "start", "A-1", "2", "--agent", "Codex")
        with patch.dict("os.environ", DAILIES_USER="Priya"):
            self.issue("B-1", "Hers")
            self.do(HOUR, "done", "B-1", "1", "--agent", "Copilot")

    def test_a_person_sees_their_issues_their_hours_and_what_got_done(self):
        page = self.ask("view=person&name=Riley&since=7d")
        self.assertEqual((page["name"], page["kind"], page["on"]), ("Riley", "person", 1))
        self.assertEqual(self.rows("view=person&name=Riley"), {"A-1": (1, 2, ["done", "going"])})
        self.assertEqual([row["name"] for row in page["pictures"]["people"]["rows"]], ["Riley"])
        self.assertEqual(
            self.entries("view=person&name=Priya&since=7d"), [("done", "B-1", ["1 task finished"])]
        )

    def test_an_assistant_shows_the_people_it_worked_for(self):
        page = self.ask("view=person&name=Copilot&since=7d")
        self.assertEqual((page["kind"], page["on"]), ("assistant", 0))
        [lane] = page["pictures"]["people"]["rows"]
        self.assertEqual((lane["name"], [block["key"] for block in lane["blocks"]]), ("Priya", ["B-1"]))

    def test_a_person_has_only_their_own_line_of_a_shared_issue(self):
        with patch.dict("os.environ", DAILIES_USER="Priya"):
            self.do(2 * MINUTE, "add", "A-1", "Hers too")
            self.do(MINUTE, "done", "A-1", "3")
        self.assertEqual(
            self.entries("view=person&name=Priya&since=7d"),
            [("done", "A-1", ["1 task finished"]), ("done", "B-1", ["1 task finished"])],
        )
        self.assertEqual(
            self.entries("view=person&name=Riley&since=7d"), [("working", "A-1", ["", "1 task finished"])]
        )

    def test_an_assistant_is_never_shown_with_another_one(self):
        self.issue("C-1", "Task")
        self.do(4 * MINUTE, "start", "C-1", "1", "--agent", "Copilot")
        for name in ("Codex", "Copilot"):
            [lane, *_] = self.ask(f"view=person&name={name}")["pictures"]["people"]["rows"]
            self.assertEqual((lane["name"], lane["with"]), ("Riley", name))

    def test_an_assistant_without_an_issue_still_has_a_page(self):
        self.tool("s9", "Shell", MINUTE, provider="Kiro", issue=None)
        page = self.ask("view=person&name=Kiro")
        self.assertEqual((page["kind"], page["on"], page["groups"]), ("assistant", 0, []))

    def test_a_name_that_only_a_tool_call_gave_still_has_a_page(self):
        self.issue("C-1", "Task")
        with patch.dict("os.environ", DAILIES_USER="Priya"):
            self.do(2 * DAY, "add", "C-1", "Another")
        self.tool("s1", "Shell", 20 * MINUTE, provider="Kiro", issue="C-1")
        self.assertEqual(self.rows("view=person&name=Kiro").keys(), {"C-1"})

    def test_nobody_has_that_name(self):
        self.assertEqual(self.refused("view=person&name=Morgan"), "Nobody has that name.")
        self.assertEqual(self.refused("view=person"), "Nobody has that name.")


class PullRequests(DrillCase):
    def test_a_stage_lists_the_issues_behind_its_blocks(self):
        for number, status in enumerate(("draft", "review", "changes", "merged"), 1):
            self.issue(f"A-{number}", "Task")
            self.do(HOUR, "pr", f"A-{number}", f"example/portal#{number}", status)
        self.issue("OTHER", "Task", project="Billing")
        self.do(HOUR, "pr", "OTHER", "example/portal#9", "review")
        page = self.ask("view=pulls&stage=review&project=Portal")
        self.assertEqual((page["label"], page["count"], page["stage"]), ("In review", 2, "review"))
        found = {row["key"]: row["pulls"] for group in page["groups"] for row in group["rows"]}
        self.assertEqual(found, {"A-2": ["example/portal#2"], "A-3": ["example/portal#3"]})
        self.assertEqual(self.ask("view=pulls&stage=review")["count"], 3)
        self.assertEqual(self.ask("view=pulls&stage=merged")["count"], 1)
        self.assertEqual(self.refused("view=pulls&stage=closed"), "Unknown stage.")


class Finished(DrillCase):
    def test_a_bar_opens_exactly_what_it_counted(self):
        self.issue("A-1", "One", "Two", "Three")
        for task, ago in (("1", 3 * HOUR), ("2", 2 * HOUR), ("3", 30 * MINUTE)):
            self.do(ago, "done", "A-1", task)
        self.issue("A-2", "One")
        start, end = round(self.now - 3 * HOUR), round(self.now - HOUR)
        page = self.ask(f"view=finished&from={start}&to={end}")
        self.assertEqual((page["count"], page["since"], page["until"]), (2, start, end))
        self.assertEqual(
            self.entries(f"view=finished&from={start}&to={end}"), [("done", "A-1", ["2 tasks finished"])]
        )
        page = self.ask(f"view=finished&from={start}")
        self.assertEqual((page["count"], page["until"]), (3, None))
        self.assertEqual(self.rows(f"view=finished&from={end}").keys(), {"A-1"})

    def test_a_time_must_be_a_recent_number(self):
        self.issue("A-1", "One")
        for value in ("", "soon", "-5", "123456789012"):
            self.assertEqual(self.refused("view=finished&from=" + value), "Invalid time.")
        old = round(self.now - 40 * DAY)
        self.assertEqual(self.refused(f"view=finished&from={old}"), "Choose a more recent time.")


class Milestones(DrillCase):
    def test_a_milestone_counts_only_its_own_tasks(self):
        self.issue("A-1", "In", "Out")
        self.issue("A-2", "Out")
        self.approve("Portal", ("First", {"A-1": [1]}))
        self.do(HOUR, "done", "A-1", "1")
        page = self.ask("view=milestone&project=Portal&milestone=first")
        self.assertEqual(
            (page["name"], page["done"], page["total"], page["left"], page["percent"]),
            ("First", 1, 1, 0, 100),
        )
        self.assertEqual(
            self.rows("view=milestone&project=Portal&milestone=first"), {"A-1": (1, 1, ["done"])}
        )
        self.assertEqual(self.refused("view=milestone&project=Portal&milestone=gone"), "Unknown milestone.")


if __name__ == "__main__":
    unittest.main()
