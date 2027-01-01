"""The pages behind a picture, and what the pictures add to the list pages. Expectations are written by hand."""

import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from dailies import live_board, pictures, web
from dailies.storage import Store

from .test_live_board import DAY, HOUR, MINUTE
from .test_pages import PagesCase

# The page scripts share one scope in the browser. Only the header and the chips need a real document.
PAGE = """
const fs = require("fs"), path = require("path"), vm = require("vm");
const [width, folder, expression] = process.argv.slice(1);
Object.assign(globalThis, {
  window: {matchMedia: () => ({matches: width === "narrow", addEventListener() {}})},
  protectedWorkspace: false, projectName: "Portal", detail: "simple", demoSeen: new Set(),
  esc: (value) => String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll('"', "&quot;"),
  stamp: (at) => new Date(at * 1000), time: (at) => "t" + at, date: (at) => "d" + at, duration: (s) => s + " s",
  answerButton: () => "", nameOf: (value) => value,
  // A test presses a button the way the page hears it.
  heard: [], document: {addEventListener: (type, run) => type === "click" && heard.push(run), dispatchEvent() {}},
  CustomEvent: class {},
  press: (dataset) => {
    const button = {dataset, setAttribute() {}, closest: () => ({querySelector: () => ({})})};
    for (const run of heard) run({target: {closest: () => button}});
  },
  getComputedStyle: () => ({getPropertyValue: () => "1"}),
});
const load = (name) => vm.runInThisContext(fs.readFileSync(path.join(folder, name), "utf8"));
load("pictures.js");
globalThis.pictures = window.pictures;
load("split.js");
globalThis.split = window.split;
load("pages.js");
globalThis.fill = () => {};
globalThis.setHeader = () => {};
globalThis.issueChips = () => {};
process.stdout.write(String(vm.runInThisContext(expression)));
"""


def draw(expression, width="wide"):
    folder = Path(web.__file__).with_name("static")
    return subprocess.run(
        ["node", "-e", PAGE, width, str(folder), expression], capture_output=True, check=True, text=True
    ).stdout


def asking(number):
    """One lane that waits for an answer, as the server sends it."""
    return dict(
        key=f"A-{number}",
        title="Guide",
        actor="Codex",
        user="Riley",
        kind="assistant",
        state="needs",
        text="Ship it?",
        at=number,
        heard=number,
        eta=None,
        ask=dict(task=1, name="Write it", at=number, question="Ship it?"),
        bars=[],
        marks=[],
        said=[],
    )


class DrillCase(PagesCase):
    def rows(self, query):
        """Give each issue of a page as its key, its tasks and its blocks."""
        return {
            row["key"]: (row["done"], row["total"], [kind for kind, _ in row["blocks"]])
            for group in self.ask(query)["groups"]
            for row in group["rows"]
        }

    def question(self, key, task, question, on="Riley", ago=HOUR):
        self.do(ago, "wait", key, str(task), question, "--on", on, "--agent", "Codex")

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


class MilestoneCounts(DrillCase):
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


class Counting(DrillCase):
    def test_a_projects_page_ring_counts_every_question(self):
        self.issue("A-1", "One", "Two", "Three")
        self.issue("A-2", "One")
        for key, task in (("A-1", 1), ("A-1", 2), ("A-1", 3), ("A-2", 1)):
            self.question(key, task, f"Ship {key} {task}?")
        [row] = self.ask("view=projects")["groups"][0]["rows"]
        self.assertEqual((row["say"], row["marks"]), ("4 questions", ["held", "held"]))

    def test_finished_tasks_are_not_delivered_work_on_any_ring(self):
        self.issue("A-1", "One")
        self.do(HOUR, "done", "A-1", "1")
        [project] = [row for group in self.ask("view=projects")["groups"] for row in group["rows"]]
        self.assertEqual(
            (project["say"], project["marks"]), ("All tasks finished, delivery not recorded", ["ended"])
        )
        [person] = [
            row
            for group in self.ask("view=people")["groups"]
            for row in group["rows"]
            if row["name"] == "Riley"
        ]
        self.assertEqual(person["marks"], ["ended"])

    def test_a_project_page_counts_every_question_it_does_not_show(self):
        for key, count in (("A-1", 3), ("A-2", 2), ("A-3", 2)):
            self.issue(key, *(f"Task {number}" for number in range(count)))
            for task in range(1, count + 1):
                self.question(key, task, f"Ship {key} {task}?")
        found = self.ask("view=project&project=Portal")["pictures"]
        self.assertEqual((len(found["needs_you"]), found["total"]), (7, 7))


class Words(DrillCase):
    def test_full_writes_out_what_a_project_finished(self):
        self.issue("A-1", "One", "Two")
        self.do(2 * HOUR, "done", "A-1", "1")
        self.issue("A-2", "Still open")
        self.issue("B-1", "Elsewhere", project="Billing")
        self.do(HOUR, "done", "B-1", "1")
        self.assertNotIn("done", self.ask("view=portfolio&project=Portal")["overview"])
        done = self.ask("view=portfolio&project=Portal&finished=1")["overview"]["done"]
        self.assertEqual(done["label"], live_board.period("overnight", self.now)["label"])
        self.assertEqual(
            [(row["key"], row["title"], row["text"], row["at"]) for row in done["issues"]],
            [("A-1", "Title of A-1", "1 task finished", self.now - 2 * HOUR)],
        )
        self.assertEqual(done["total"], 1)


class Milestones(DrillCase):
    def setUp(self):
        super().setUp()
        self.issue("A-1", "Inside", "Also inside", "Outside")
        self.approve("Portal", ("First", {"A-1": [1, 2]}))

    def feed(self):
        entries = self.ask("view=milestone&project=Portal&milestone=first")["pictures"]["feed"]["entries"]
        return [
            (entry["kind"], entry["text"], [line["done"] for line in entry["lines"]]) for entry in entries
        ]

    def test_the_feed_counts_only_the_tasks_of_the_milestone(self):
        for task in ("1", "3"):
            self.do(HOUR, "done", "A-1", task)
        self.assertEqual(self.feed(), [("done", "", ["1 task finished"])])

    def test_work_on_another_task_is_not_the_milestones_news(self):
        self.do(30 * MINUTE, "start", "A-1", "3", "--agent", "Codex")
        self.assertEqual(self.feed(), [])
        self.question("A-1", 3, "Outside question?", ago=20 * MINUTE)
        self.assertEqual(self.feed(), [])
        self.do(MINUTE, "done", "A-1", "1")
        self.assertEqual(self.feed(), [("done", "", ["1 task finished"])])

    def test_a_milestone_task_says_what_it_is_doing(self):
        self.do(5 * MINUTE, "start", "A-1", "1", "--agent", "Codex")
        self.assertEqual(self.feed(), [("working", "Inside", [""])])
        self.question("A-1", 2, "Which color?", on="Priya", ago=4 * MINUTE)
        # Waiting outranks working, on a milestone as on every other page.
        self.assertEqual(self.feed(), [("waiting", "Also inside", [""])])
        self.question("A-1", 1, "Which size?", ago=3 * MINUTE)
        self.assertEqual(self.feed(), [("needs_you", "Which size?", [""])])

    def test_a_milestone_task_that_waits_or_failed_says_so(self):
        self.question("A-1", 1, "Vendor reply", on="Priya")
        self.assertEqual(self.feed(), [("waiting", "Inside", [""])])
        self.do(30 * MINUTE, "add", "A-1", "Check", "--test")
        self.do(MINUTE, "result", "A-1", "4", "fail", "Broken")
        # A check added to a planned issue joins its milestone.
        self.assertEqual(self.feed(), [("stuck", "Check", [""])])


class SharedIssue(DrillCase):
    def test_a_person_page_leaves_out_what_only_somebody_else_is_doing(self):
        self.issue("A-1", "One", "Two")
        with patch.dict("os.environ", DAILIES_USER="Priya"):
            self.do(2 * HOUR, "done", "A-1", "1", "--agent", "Copilot")
        self.do(MINUTE, "start", "A-1", "2", "--agent", "Codex")
        self.assertEqual(
            self.entries("view=person&name=Priya&since=7d"), [("done", "A-1", ["1 task finished"])]
        )
        self.assertEqual(self.entries("view=person&name=Riley&since=7d"), [("working", "A-1", [""])])


class PlacedPullRequests(DrillCase):
    def test_an_issue_places_a_pull_request_where_the_stage_chart_does(self):
        self.issue("A-1", "Task")
        for status in ("changes", "draft"):
            self.do(HOUR, "pr", "A-1", "example/portal#1", status)
        self.do(HOUR, "pr", "A-1", "example/portal#2", "draft")
        self.do(HOUR, "pr", "A-1", "example/portal#3", "closed")
        issue = self.ask("view=work&issue=A-1")["issue"]
        self.assertEqual(
            [(pull["ref"][-1], pull["place"], pull["asked"]) for pull in issue["prs"]],
            [("1", "review", True), ("2", "draft", False), ("3", "closed", False)],
        )


class SharedByEveryPage(DrillCase):
    """The same facts as on Now: who did what, open waits, unlinked work and each pull request once."""

    def handoff(self):
        self.issue("A-1", "Shared", "Alone")
        with patch.dict("os.environ", DAILIES_USER="Olive"):
            self.do(3 * HOUR, "start", "A-1", "1", "--agent", "Claude")
            self.do(2 * HOUR, "pause", "A-1", "1", "--agent", "Claude")
        self.do(HOUR, "start", "A-1", "1", "--agent", "Codex")
        self.do(30 * MINUTE, "done", "A-1", "1", "--agent", "Codex")
        self.do(20 * MINUTE, "start", "A-1", "2", "--agent", "Codex")

    def interleaved(self, query, step):
        """Let a request for another project use the shared cache just before one step of a page."""
        cache = live_board.BoardCache()
        real = getattr(pictures, step)

        def late(*args, **kwargs):
            with self.store() as store:
                live_board.read(store, "Riley", self.now, project="Dispatch", cache=cache)
            return real(*args, **kwargs)

        with patch.object(pictures, step, late):
            return self.ask(query, board=cache)["pictures"]

    def worked(self):
        for key, project in (("A-1", "Portal"), ("B-1", "Dispatch")):
            self.issue(key, "Task", project=project)
            self.do(2 * HOUR, "start", key, "1")
            self.do(HOUR, "done", key, "1")

    def blocks(self, found):
        return sorted(block["key"] for row in found["people"]["rows"] for block in row["blocks"])

    def test_another_request_cannot_change_a_project_page(self):
        self.worked()
        found = self.interleaved("view=project&project=Portal", "project_page")
        self.assertEqual([entry["key"] for entry in found["feed"]["entries"]], ["A-1"])
        self.assertEqual(self.blocks(found), ["A-1"])

    def test_another_request_cannot_change_the_hours_on_a_people_or_person_page(self):
        self.worked()
        for query in ("view=people", "view=person&name=Riley"):
            with self.subTest(query):
                self.assertEqual(self.blocks(self.interleaved(query, "shift")), ["A-1", "B-1"])

    def test_a_milestone_plan_is_read_while_the_shared_cache_is_held(self):
        self.issue("A-1", "In")
        self.approve("Portal", ("First", {"A-1": [1]}))
        cache = live_board.BoardCache()
        real = cache.milestones
        held = []

        def plan(*args):
            held.append(cache.lock.locked())
            return real(*args)

        with patch.object(cache, "milestones", plan):
            self.ask("view=milestone&project=Portal&milestone=first", board=cache)
        self.assertEqual(held, [True])

    def test_an_issue_names_who_had_a_task_before_a_handoff(self):
        self.handoff()
        tasks = self.ask("view=work&issue=A-1")["issue"]["tasks"]
        self.assertEqual(
            {task["name"]: (task["actor"], task.get("before")) for task in tasks},
            {"Shared": ("Codex", [dict(actor="Claude", user="Olive")]), "Alone": ("Codex", None)},
        )

    def test_somebody_working_is_on_the_people_page_while_another_task_asks(self):
        self.issue("A-1", "Build", "Ask")
        self.do(10 * MINUTE, "start", "A-1", "1", "--agent", "Codex")
        self.question("A-1", 2, "Which port?", ago=5 * MINUTE)
        for query in ("view=people", "view=person&name=Codex", "view=project&project=Portal"):
            with self.subTest(query):
                [row] = self.ask(query)["pictures"]["people"]["rows"]
                self.assertEqual((row["working"], row["with"]), (True, "Codex"))

    def test_an_old_wait_is_drawn_on_the_people_and_person_pages(self):
        self.issue("A-1", "Ask")
        self.question("A-1", 1, "Which port?", ago=20 * HOUR)
        for query in ("view=people", "view=person&name=Riley&since=5h"):
            with self.subTest(query):
                found = self.ask(query)["pictures"]["people"]["rows"]
                self.assertEqual(
                    [(row["name"], [block["kind"] for block in row["blocks"]]) for row in found],
                    [("Riley", ["waiting"])],
                )

    def test_an_assistant_has_only_its_own_work_with_no_issue(self):
        self.tool("s1", "Shell", 3 * MINUTE, provider="Kiro", issue=None)
        self.tool("s2", "Edit", 2 * MINUTE, provider="Codex", issue=None)
        [entry] = self.ask("view=person&name=Kiro")["pictures"]["feed"]["entries"]
        self.assertEqual((entry["key"], entry["title"]), (None, "Work not linked to an issue"))
        self.assertEqual([who["actor"] for line in entry["lines"] for who in line["who"]], ["Kiro"])

    def test_a_pull_request_on_two_issues_is_in_one_stage_and_counts_once(self):
        for key, ago, status in (("A-1", 3 * HOUR, "review"), ("A-2", HOUR, "approved")):
            self.issue(key, "Task")
            self.do(ago, "pr", key, "example/portal#7", status)
        chart = self.ask("view=project&project=Portal")["pictures"]["pulls"]
        self.assertEqual({row["stage"]: row["count"] for row in chart if row["count"]}, {"approved": 1})
        self.assertEqual(self.ask("view=pulls&stage=review")["count"], 0)
        self.assertEqual(self.ask("view=pulls&stage=approved")["count"], 1)
        self.assertEqual(self.rows("view=pulls&stage=approved").keys(), {"A-1", "A-2"})


class AnotherDatabase(DrillCase):
    """A server keeps running while somebody replaces or restores the database under it."""

    def history(self, task, ago):
        self.issue("A-1", task, "Second")
        self.do(ago + HOUR, "start", "A-1", "1")
        self.do(ago, "done", "A-1", "1")
        self.do(ago, "pr", "A-1", "example/portal#1", "review")
        self.approve("Portal", ("First", {"A-1": [1]}))

    def test_no_page_shows_what_a_replaced_database_said(self):
        self.history("Old task", 3 * HOUR)
        queries = (
            "view=project&project=Portal",
            "view=people",
            "view=person&name=Riley&since=7d",
            f"view=finished&from={round(self.now - 5 * HOUR)}",
            "view=pulls&stage=review",
            "view=milestone&project=Portal&milestone=first",
        )
        caches = {query: live_board.BoardCache() for query in queries}
        for query, cache in caches.items():
            self.ask(query, board=cache)
        other = self.path.with_name("other.db")
        with patch.object(self, "path", other), patch.dict("os.environ", DAILIES_DB=str(other)):
            self.history("New task", 2 * HOUR)
        os.replace(other, self.path)
        for query, cache in caches.items():
            with self.subTest(query):
                self.assertEqual(self.ask(query, board=cache), self.ask(query))

    def test_a_restored_backup_takes_a_milestone_back_with_it(self):
        self.issue("A-1", "One")
        self.approve("Portal", ("First", {"A-1": [1]}))
        backup = self.path.read_bytes()
        self.do(HOUR, "done", "A-1", "1")
        cache = live_board.BoardCache()
        query = "view=milestone&project=Portal&milestone=first"
        self.assertEqual(self.ask(query, board=cache)["done"], 1)
        self.path.write_bytes(backup)
        self.assertEqual(self.ask(query, board=cache)["done"], 0)

    @unittest.skipUnless(shutil.which("node"), "Requires Node.js to run the browser script")
    def test_a_resumed_task_that_went_quiet_ends_where_its_timer_expired(self):
        self.issue("A-1", "Build")
        self.do(5 * HOUR, "start", "A-1", "1")
        self.do(4 * HOUR, "pause", "A-1", "1")
        self.do(2 * HOUR, "start", "A-1", "1")
        issue = self.ask("view=work&issue=A-1")["issue"]
        html = draw(
            f"globalThis.data = {{now: {self.now}, viewer: 'Riley'}}; simpleTasks({json.dumps(issue)})"
        )
        # The clock runs five hours to now. The last start was two hours ago, so it expired half an hour ago.
        self.assertIn('<rect class="block worked" x="0.00%" y="10" width="90.00%"', html)


def today(lanes, styled=True, names=None):
    """Today's lanes on a project page, from the lanes of one issue."""
    group = dict(key="A-1", title="Guide", project="Portal", done=0, total=1, lanes=lanes, count=len(lanes))
    found = dict(
        since=0,
        until=7200,
        who="",
        counts=dict(everyone=len(lanes), needs=0, quiet=0, agents=0, working=0),
        asks=[],
        groups=[group],
        more=dict(issues=0, lanes=0, shown=50),
        heard=5,
    )
    needs = [dict(key="A-2", title="Plan", task=1, at=5, question="Ship it?", who=[])]
    sheet = "" if styled else "globalThis.getComputedStyle = () => ({getPropertyValue: () => ''}); "
    sheet += "document.createElement = () => ({}); document.head = {append() {}}; "
    sheet += f"globalThis.nameOf = (value) => ({json.dumps(names or {})})[value] ?? value; "
    options = f'{{to: {{issue: (key) => `href="#${{key}}"`}}, needs: {json.dumps(needs)}, stuck: []}}'
    return draw(f"{sheet}split.day({json.dumps(found)}, {options})")


def lane(state, text):
    row = dict(key="A-1", actor="Codex", user="Riley", kind="assistant", state=state, text=text)
    row.update(at=5, heard=5, eta=None, ask=None, bars=[], marks=[], said=[])
    return row


@unittest.skipUnless(shutil.which("node"), "Requires Node.js to run the browser script")
class Lanes(unittest.TestCase):
    def test_a_lane_keeps_the_state_word_out_of_sight_and_in_its_open_row(self):
        html = today([lane("working", "Check contrast")])
        self.assertIn('<small><span class="sr">Working: </span>Check contrast</small>', html)
        self.assertIn('<p class="st"><b>Working</b> Check contrast</p>', html)

    def test_stuck_work_says_where_to_look(self):
        html = today([lane("stuck", "Tests failed")])
        self.assertRegex(html, r'<b>Stuck</b> <a class="link" id="see-[^"]+" href="#A-1">See where</a>')

    def test_a_wait_names_the_person_and_not_their_address(self):
        row = lane("waiting", "Waiting for pia@example.com: Which colour?")
        html = today([dict(row, on="pia@example.com")], names={"pia@example.com": "Pia Stone"})
        self.assertNotIn("pia@example.com", html)
        self.assertIn('<span class="say">Waiting for Pia Stone</span>', html)
        self.assertIn('<p class="st"><b>Waiting</b> Waiting for Pia Stone: Which colour?</p>', html)

    def test_a_row_without_bars_gives_its_title_the_whole_side(self):
        sheet = Path(web.__file__).with_name("static").joinpath("split.css").read_text()
        self.assertIn(".today .ln > .r:first-child > .p > div.nm { grid-column: 1 / -1; }", sheet)
        self.assertIn(".today div.nm b { max-width: calc(100% - 26px); }", sheet)

    def test_a_page_without_its_stylesheet_says_so_and_keeps_the_questions(self):
        html = today([lane("working", "Check contrast")], styled=False)
        self.assertIn("Part of this page did not load.", html)
        self.assertIn("data-reload>Reload the page</button>", html)
        self.assertIn("Ship it?", html)
        self.assertNotIn("Check contrast", html)

    def test_the_finished_chart_starts_at_the_first_hour_with_work(self):
        bins = [dict(at=0, count=0), dict(at=1, count=0), dict(at=2, count=3), dict(at=3, count=0)]
        done = dict(total=3, bins=bins, step=3600)
        html = draw(
            f"pictures.finished({json.dumps(done)}, "
            "{label: 'since 6 PM yesterday', hour: (at) => 'h' + at, day: String, to: {}})"
        )
        self.assertIn("3 tasks finished since 6 PM yesterday", html)
        self.assertEqual(re.findall(r"<small>([^<]*)</small>", html), ["h2", "Now"])

    def test_the_ring_key_names_only_what_the_rings_show(self):
        waiting = dict(name="Docs", text="Next up", marks=["rest"], state="next")
        html = draw(f"pictures.ringKeys({json.dumps([waiting])})")
        self.assertIn("Not started", html)
        for unused in ("Delivered", "Being worked on", "Needs a look", "All tasks finished"):
            self.assertNotIn(unused, html)


@unittest.skipUnless(shutil.which("node"), "Requires Node.js to run the browser script")
class Pages(unittest.TestCase):
    def project_page(self, width):
        asks = [
            dict(key=f"A-{number}", title="Guide", task=1, at=number, question="Ship it?", who=[])
            for number in range(7)
        ]
        row = dict(key="A-1", title="Guide", text="Write it", state="working", label="Working")
        row.update(blocks=[], owner="Riley", done=0, total=1)
        person = dict(name="Priya", working=False, blocks=[])
        drawn = dict(
            needs_you=asks,
            stuck=[],
            total=7,
            feed=dict(
                entries=[
                    dict(
                        key="A-1",
                        title="Guide",
                        kind="working",
                        at=5,
                        text="",
                        who=[],
                        done="",
                        lines=[],
                        others=0,
                    )
                ],
                working=0,
                more=0,
            ),
            people=dict(since=0, total=2, rows=[person, dict(person, name="Sam")]),
            pulls=[dict(stage="review", label="In review", count=1, asked=0)],
        )
        page = dict(
            done=0,
            total=1,
            now=10,
            waiting=3,
            unplanned=0,
            milestones=[],
            milestones_total=0,
            states=dict(needs_you=3),
            counts=dict(working=1),
            chosen="",
            groups=[dict(id="working", label="Working", count=1, rows=[row])],
            pictures=drawn,
            day=dict(
                since=0,
                until=10,
                who="",
                counts=dict(everyone=7, needs=7, quiet=0, agents=7, working=0),
                asks=[asking(number) for number in range(3)],
                groups=[],
                more=dict(issues=0, lanes=0, shown=50),
                heard=5,
            ),
        )
        return draw(f"globalThis.data = {json.dumps(page)}; projectPage()", width)

    def order(self, html):
        return re.findall(r'class="(today)(?: issues)?"|id="(strip)-|data-tile="(feed|pulls|people)"', html)

    def test_a_project_page_says_how_many_questions_are_hidden(self):
        self.assertIn("Show all 7 that need you", self.project_page("wide"))

    def test_the_document_follows_the_order_on_screen(self):
        wide = ["".join(found) for found in self.order(self.project_page("wide"))]
        narrow = ["".join(found) for found in self.order(self.project_page("narrow"))]
        # Today's lanes lead, then the issues, what happened and what is to come. A phone keeps that order.
        self.assertEqual(wide, ["today", "today", "strip", "feed", "pulls"])
        self.assertEqual(narrow, wide)

    def test_an_issue_row_puts_done_tasks_before_the_line_and_the_rest_after_it(self):
        row = dict(
            key="A-1", title="Guide", text="Write it", state="working", label="Working", owner="Priya"
        )
        row.update(done=1, total=3, blocks=[["done", "Plan"], ["going", "Write it"], ["rest", "Ship"]])
        html = draw(f"pictures.issueRow({json.dumps(row)}, '')")
        before, after = html.split('<span class="f">')
        self.assertIn('<i class="done"', before)
        self.assertNotIn('class="going"', before)
        self.assertIn('aria-label="2 tasks left"><i class="going"', after)
        self.assertNotIn('class="done"', after)
        for part in ("Guide", "Working", "Priya · 1 of 3 tasks"):
            self.assertIn(part, before)

    def test_the_issue_filters_are_one_quiet_switch(self):
        html = self.project_page("wide")
        switch = html.split('aria-label="Show issues">')[1].split("</span>")[0]
        self.assertIn('data-show="" \n    aria-pressed="true">Open 1</button>'.replace(" \n", "\n"), switch)
        self.assertNotIn('class="pill"', switch)

    def test_a_finished_list_gives_each_issue_its_time_count_and_link(self):
        finished = dict(
            label="since 6 PM yesterday",
            total=3,
            issues=[dict(key="A-1", title="Guide", at=5, text="1 task finished")],
        )
        html = draw(f"globalThis.data = {{now: 9}}; finishedList({json.dumps(finished)})")
        for part in (
            "Done since 6 PM yesterday",
            'data-key="A-1"',
            "1 task finished",
            "t5",
            "2 more issues.",
        ):
            self.assertIn(part, html)

    def test_a_card_that_cuts_a_name_short_still_gives_it(self):
        row = dict(
            key="A-1",
            title="A long guide",
            text="Write it",
            state="working",
            label="Working",
            blocks=[],
            total=0,
        )
        self.assertIn('title="A long guide: Write it"', draw(f"pictures.strip({json.dumps(row)}, '')"))
        ring = dict(name="A long project", text="Write it", marks=[], say="1 working", state="working")
        self.assertIn('title="A long project: Write it"', draw(f"pictures.dial({json.dumps(ring)}, '')"))

    def test_a_pull_request_shows_where_the_server_placed_it(self):
        pull = dict(status="draft", place="review", asked=True)
        html = draw(f"pictures.way({json.dumps(pull)}, 'Guide')")
        self.assertIn('aria-current="step"><span class="stop">', html)
        here = html.split('class="here"')[1].split("</li>")[0]
        self.assertIn("<small>Changes asked for</small>", here)

    def test_a_task_that_changed_hands_names_who_had_it_before(self):
        task = dict(id=1, name="Guide", status="active", children=[], paused_at=None, waits=[], seconds=4)
        task.update(user="Riley", actor="Codex", before=[dict(actor="Claude", user="Olive")], started=1)
        issue = dict(key="A-1", tasks=[task])
        html = draw(f"globalThis.data = {{now: 9, viewer: 'Riley'}}; simpleTasks({json.dumps(issue)})")
        self.assertIn("Riley with Codex, after Olive with Claude</small>", html)

    def test_a_title_that_writes_its_facts_stays_a_button_on_every_page(self):
        rows = [dict(name="Priya", working=False, blocks=[])]
        lanes = f"pictures.people({json.dumps(dict(since=0, total=1, rows=rows))}, {{to: {{issue: () => ''}}, now: 9, hour: time, time}})"
        self.assertIn('data-words="people"', draw(f"pictures.words(false); {lanes}"))
        again = draw(f"pictures.toggle('people'); pictures.fold(); {lanes}")
        self.assertIn('class="lane"', again)


if __name__ == "__main__":
    unittest.main()


def busy(counts, needs=(), stuck=(), failing=(), heard=5, now=7200, filtered="", waiting_text=None):
    """A Now page's lanes, with this many of each state, one issue to each."""
    groups = []
    for state, count in counts.items():
        for number in range(count):
            key = f"{state[0].upper()}-{number}"
            row = dict(
                lane(state, f"{state} {number}"), key=key, actor=f"Agent-{key}", heard=heard, at=heard
            )
            groups.append(
                dict(key=key, title=f"Title {key}", project="Portal", done=0, total=1, lanes=[row], count=1)
            )
    return dict(
        since=0,
        until=now,
        who=filtered,
        counts=dict(everyone=len(groups), needs=len(needs), quiet=0, agents=0, working=0),
        asks=[],
        groups=groups,
        tally=[[state, count, heard] for state, count in counts.items() if count],
        failing=list(failing),
        more=dict(issues=0, lanes=0, shown=50),
        heard=heard,
    )


def calm(found, stuck=(), setup=""):
    options = (
        '{to: {issue: (key) => `href="#${key}"`}, needs: [], stuck: %s, fold: true, led: false}'
        % json.dumps(list(stuck))
    )
    sheet = "globalThis.nameOf = (value) => value; document.activeElement = null; "
    return draw(f"{sheet}{setup}split.day({json.dumps(found)}, {options})")


def lane_id(row):
    """The name the page gives one lane."""
    return draw(
        'const row = %s; const found = /data-lane="([^"]*)"/.exec(split.day(%s, {fold: false, to: {issue: () => \'\'}})); found[1]'
        % (
            json.dumps(row),
            json.dumps(
                dict(
                    busy({}),
                    groups=[
                        dict(key=row["key"], title="T", project="P", done=0, total=1, lanes=[row], count=1)
                    ],
                    counts=dict(everyone=1, needs=0, quiet=0, agents=0, working=0),
                )
            ),
        )
    )


def folds(html):
    return re.findall(r'data-more="(\w+)" aria-expanded="false"><b>([^<]*)</b>', html)


def in_sight(html):
    """The lanes outside every fold."""
    return re.findall(
        r"Agent-([A-Z]-\d+)</b>",
        re.sub(r"<ul data-more-list=.*?</ul></li>(?=<li|</ul>)", "", html, flags=re.S),
    )


@unittest.skipUnless(shutil.which("node"), "Requires Node.js to run the browser script")
class Folding(unittest.TestCase):
    def test_eight_rows_or_fewer_are_not_folded_and_keep_working_before_waiting(self):
        html = calm(busy(dict(waiting=4, working=4)))
        self.assertEqual(folds(html), [])
        self.assertLess(html.index('class="ln working"'), html.index('class="ln waiting"'))

    def test_nine_rows_keep_three_stuck_open_and_fold_each_other_state_to_a_line(self):
        html = calm(busy(dict(stuck=5, waiting=2, working=3, quiet=1), heard=5, now=9000))
        self.assertIn("<h3>Stuck · 5</h3>", html)
        self.assertEqual(
            folds(html),
            [
                ("stuck", "2 more stuck"),
                ("waiting", "Waiting on someone else · 2"),
                ("working", "Working · 3"),
                ("quiet", "Quiet · 1"),
            ],
        )
        self.assertEqual(html.count('data-more-list="stuck" hidden'), 1)

    def test_stuck_work_heard_in_the_last_hour_is_never_folded(self):
        html = calm(busy(dict(stuck=7, working=3), heard=6000, now=7200))
        self.assertNotIn(("stuck", "4 more stuck"), folds(html))
        self.assertEqual(html.count('class="ln stuck"'), 7)

    def test_an_issue_under_a_more_urgent_state_takes_its_other_lanes_out_of_the_lower_counts(self):
        found = busy(dict(working=7, waiting=1))
        mixed = found["groups"][-1]
        mixed["lanes"].append(dict(mixed["lanes"][0], actor="Agent-M-0", state="working"))
        found["tally"] = [["working", 8, 5], ["waiting", 1, 5]]
        html = calm(found)
        self.assertIn(("working", "Working \u00b7 7"), folds(html))
        self.assertNotIn("load-working", html)

    def test_stuck_work_is_kept_in_sight_by_when_it_was_last_heard(self):
        found = busy(dict(stuck=7, working=3), heard=6000, now=7200)
        for group in found["groups"]:
            group["lanes"][0]["at"] = 5
        self.assertEqual(calm(found).count('class="ln stuck"'), 7)
        self.assertNotIn(("stuck", "4 more stuck"), folds(calm(found)))

    def test_an_issue_somebody_is_in_stays_in_sight_when_its_state_changes(self):
        first = busy(dict(working=8, quiet=1))
        moved = busy(dict(working=8, quiet=1))
        moved["groups"][0]["lanes"][0]["state"] = "quiet"
        moved["tally"] = [["working", 7, 5], ["quiet", 2, 5]]
        key = moved["groups"][0]["key"]
        for setup in (
            "document.activeElement = {id: '', closest: () => ({dataset: {groupRow: '%s'}})}; " % key,
            # A lane they opened, with focus somewhere else.
            "press({lane: '%s'}); " % lane_id(moved["groups"][0]["lanes"][0]),
        ):
            with self.subTest(setup=setup):
                html = calm(
                    moved,
                    setup=f"split.day({json.dumps(first)}, {{fold: true, to: {{issue: () => ''}}}}); {setup}",
                )
                self.assertIn('<ul data-more-list="quiet">', html)
                self.assertIn('<ul data-more-list="working" hidden>', html)
        # Nobody is in it, so the fold stays closed.
        html = calm(
            moved, setup=f"split.day({json.dumps(first)}, {{fold: true, to: {{issue: () => ''}}}}); "
        )
        self.assertIn('<ul data-more-list="quiet" hidden>', html)

    def test_a_filter_cannot_ask_for_every_question_so_the_page_says_it_must_be_asked_again(self):
        asked = "const q = (every) => { const into = new URLSearchParams(); const all = split.params(into, every); return [all, String(into)]; }; "
        found = draw(
            f"{asked}const before = q(true); press({{who: 'quiet'}}); JSON.stringify([before, q(true), q(false)])"
        )
        self.assertEqual(
            json.loads(found), [[True, "who=every"], [False, "who=quiet"], [False, "who=quiet"]]
        )
        script = Path(web.__file__).with_name("static").joinpath("now.js").read_text(encoding="utf-8")
        self.assertIn("if (!split.params(params, allNeeds && !projectView) && !projectView) {", script)

    def test_a_filter_shows_every_row_it_matches(self):
        self.assertEqual(folds(calm(busy(dict(working=12), filtered="agents"))), [])

    def test_lanes_the_server_left_out_are_counted_and_can_be_loaded(self):
        found = busy(dict(working=3, waiting=9))
        found["tally"] = [["working", 70, 5], ["waiting", 9, 5]]
        html = calm(found)
        self.assertIn(("working", "Working · 70"), folds(html))
        self.assertIn('id="load-working" data-lanes="250">Load 50 more of 67</button>', html)

    def test_a_failure_with_its_own_lane_is_not_listed_twice(self):
        row = dict(key="S-9", project="Portal", title="Old one", text="Broke", at=5)
        found = busy(dict(stuck=1, working=9), failing=["S-9"])
        self.assertNotIn("Old one", calm(found, stuck=[row]))
        found["failing"] = []
        html = calm(found, stuck=[row])
        self.assertIn('class="ln stuck loose"', html)
        self.assertIn("<h3>Stuck · 2</h3>", html)


@unittest.skipUnless(shutil.which("node"), "Requires Node.js to run the browser script")
class Questions(unittest.TestCase):
    def lead(self, sent, total, open_="false", rows=50):
        asks = [
            dict(key=f"A-{number}", title="Guide", task=1, at=number, question=f"Ship {number}?", who=[])
            for number in range(sent)
        ]
        return draw(
            f"split.lead({json.dumps(asks)}, {total}, {{to: {{issue: () => ''}}, ask: () => '', "
            f"open: {open_}, rows: {rows}, now: 100}})"
        )

    def test_the_button_says_the_true_total(self):
        self.assertIn(">Show all 1,200</button>", self.lead(30, 1200))

    def test_all_questions_come_fifty_at_a_time(self):
        html = self.lead(120, 120, "true")
        self.assertEqual(html.count("<li>"), 49)
        self.assertIn(">Show 50 more</button>", html)
        self.assertNotIn("more-questions", self.lead(120, 120, "true", 200))
        self.assertIn("Ship 119?", self.lead(120, 120, "true", 200))


class Shape(unittest.TestCase):
    STATIC = Path(web.__file__).with_name("static")

    def test_the_switches_stand_below_what_needs_you(self):
        page = (self.STATIC / "now.html").read_text(encoding="utf-8")
        header, main = page.split("<main", 1)
        self.assertNotIn('id="controls"', header)
        order = [main.index(f'id="{name}"') for name in ("lead", "controls", "pictures")]
        self.assertEqual(order, sorted(order))

    def test_a_stuck_reason_has_room_and_takes_the_width_on_a_phone(self):
        sheet = (self.STATIC / "split.css").read_text(encoding="utf-8")
        self.assertIn("line-height: 1.35; font-size: 14px;", sheet)
        self.assertIn("padding-block: 10px;", sheet)
        self.assertIn(
            ".today .ln.loose > .r { position: relative; z-index: 1; grid-template-columns: minmax(0, 1fr);",
            sheet,
        )

    def test_now_starts_with_three_lines_of_what_happened(self):
        script = (self.STATIC / "now.js").read_text(encoding="utf-8")
        self.assertIn("let feedRows = projectView ? 12 : 3;", script)
        self.assertIn('earlierLabel: "Show more"', script)
