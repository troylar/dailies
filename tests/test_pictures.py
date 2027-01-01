"""The pictures on the Now page. Every expected count, time and word is written by hand here."""

import json
import re
import shutil
import subprocess
import unittest
from collections import Counter
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from dailies import live_board, pictures, web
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
        """Each entry as (badge, issue, its lines), a line as (who, what finished, minutes ago)."""
        return [
            (
                entry["kind"],
                entry["key"],
                [
                    ([who["actor"] for who in line["who"]], line["done"], self.ago(line["at"]))
                    for line in entry["lines"]
                ],
            )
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
                        marks=["ended", "going", "held", "rest"],
                        questions=0,
                        stuck=1,
                        tally=[["ended", 1], ["going", 1], ["held", 1], ["rest", 1]],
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

    def test_an_issue_that_needs_you_is_not_also_counted_as_stuck(self):
        self.issue("A-1", "One", "Two", "Three", "Four", "Five")
        self.add_test("A-1")
        for task in "12345":
            self.do(HOUR, "wait", "A-1", task, f"Ship sample {task}?", "--on", "Riley")
        self.do(30 * MINUTE, "result", "A-1", "6", "fail", "Two tests fail")
        self.issue("B-1")
        self.add_test("B-1")
        self.do(20 * MINUTE, "result", "B-1", "1", "fail", "One test fails")
        found = self.pictures()
        [ring] = found["projects"]["rows"]
        self.assertEqual(
            (ring["text"], ring["questions"], ring["stuck"], ring["marks"]),
            ("5 questions", 5, 1, ["held", "held"]),
        )
        self.assertEqual(
            [(row["key"], row["text"], row["task"]) for row in found["stuck"]],
            [("B-1", "One test fails", "Check")],
        )
        report = self.page()[2]["now"]["counts"]
        self.assertEqual((report["needs_you"], report["stuck"]), (5, 1))

    def test_a_failure_on_paused_work_is_not_counted(self):
        self.issue("A-1")
        self.add_test("A-1")
        self.do(HOUR, "result", "A-1", "1", "fail", "Two tests fail")
        self.do(MINUTE, "pause", "A-1")
        found = self.pictures()
        self.assertEqual((found["projects"]["rows"][0]["stuck"], found["stuck"]), (0, []))

    def test_finished_tasks_are_not_drawn_as_delivered_work(self):
        self.issue("OPEN", "Show the report", project="Checks")
        self.do(HOUR, "done", "OPEN", "1")
        self.issue("SHIPPED", "Ship it", project="Portal")
        self.do(DAY, "stages", "SHIPPED", "Released")
        self.do(HOUR, "done", "SHIPPED", "1")
        self.do(HOUR, "stage", "SHIPPED", "Released")
        found = {
            row["name"]: (row["state"], row["text"], row["marks"])
            for row in self.pictures()["projects"]["rows"]
        }
        self.assertEqual(
            found,
            {
                "Checks": ("tasks_done", "All tasks finished, delivery not recorded", ["ended"]),
                "Portal": ("done", "Done", ["done"]),
            },
        )

    def test_words(self):
        for states, text in (
            (dict(needs_you=2, stuck=1), "2 questions"),
            (dict(waiting=3, quiet=1), "3 waiting"),
            (dict(done=4), "Done"),
            (dict(done=1, tasks_done=1), "All tasks finished, delivery not recorded"),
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

    def test_a_handoff_keeps_each_persons_own_hours(self):
        self.issue("A-1", "Task")
        self.do(2 * HOUR, "start", "A-1", "1", "--agent", "Codex")
        self.do(90 * MINUTE, "pause", "A-1", "1", "--agent", "Codex")
        with patch.dict("os.environ", DAILIES_USER="Olive"):
            self.do(HOUR, "start", "A-1", "1", "--agent", "Claude")
            self.do(30 * MINUTE, "done", "A-1", "1", "--agent", "Claude")
        self.assertEqual(
            self.lanes(), {"Olive": [("A-1", "worked", 60, 30)], "Riley": [("A-1", "worked", 120, 90)]}
        )

    def test_somebody_working_is_on_now_while_another_task_asks_or_failed(self):
        self.issue("A-1", "Build", "Ask")
        self.do(10 * MINUTE, "start", "A-1", "1", "--agent", "Codex")
        self.do(5 * MINUTE, "wait", "A-1", "2", "Which port?", "--on", "Riley", "--agent", "Claude")
        self.issue("A-2", "Build")
        self.add_test("A-2")
        with patch.dict("os.environ", DAILIES_USER="Olive"):
            self.do(10 * MINUTE, "start", "A-2", "1", "--agent", "Copilot")
            self.do(5 * MINUTE, "result", "A-2", "2", "fail", "Broken", "--agent", "Copilot")
        self.assertEqual(
            {row["name"]: (row["working"], row["with"]) for row in self.pictures()["people"]["rows"]},
            {"Riley": (True, "Codex"), "Olive": (True, "Copilot")},
        )

    def test_a_wait_older_than_the_hours_drawn_is_still_drawn(self):
        self.issue("A-1", "Ask")
        self.do(20 * HOUR, "wait", "A-1", "1", "Which port?", "--on", "Riley")
        self.issue("A-2", "Hold")
        with patch.dict("os.environ", DAILIES_USER="Olive"):
            self.do(30 * HOUR, "wait", "A-2", "1", "The vendor has not replied")
        self.assertEqual(
            self.lanes(),
            {"Olive": [("A-2", "waiting", 300, None)], "Riley": [("A-1", "waiting", 300, None)]},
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

    def test_a_pull_request_on_two_issues_counts_once_where_it_was_last_seen(self):
        self.issue("A-1", "Task")
        self.issue("A-2", "Task")
        self.do(3 * HOUR, "pr", "A-1", "example/portal#7", "review")
        self.do(2 * HOUR, "pr", "A-2", "https://github.com/Example/portal/pull/7", "review")
        self.do(2 * HOUR, "pr", "A-1", "example/portal#8", "changes")
        self.do(HOUR, "pr", "A-2", "example/portal#8", "approved")
        self.do(2 * HOUR, "pr", "A-1", "example/portal#9", "merged")
        self.do(HOUR, "pr", "A-2", "example/portal#9", "merged")
        found = {row["stage"]: (row["count"], row["asked"]) for row in self.pictures()["pulls"]}
        self.assertEqual(found, dict(draft=(0, 0), review=(1, 0), approved=(1, 0), merged=(1, 0)))


class Feed(PictureCase):
    def person(self, name, ago, *args):
        with patch.dict("os.environ", DAILIES_USER=name):
            self.do(ago, *args)

    def test_work_with_no_issue_is_in_the_feed(self):
        self.issue("A-1", "Task")
        self.tool("s1", "Shell", 3 * MINUTE, issue=None)
        self.tool("s2", "Edit", 2 * MINUTE, issue=None, provider="Codex")
        self.assertEqual(
            self.feed(),
            [("working", None, [(["Codex"], "", 2), (["Claude Code"], "", 3)])],
        )
        [entry] = self.pictures()["feed"]["entries"]
        self.assertEqual((entry["title"], entry["text"]), ("Work not linked to an issue", "Editing files"))

    def test_each_person_keeps_their_own_line_and_time(self):
        self.issue("A-1", "Write the guide", "Review the guide")
        self.person("Olive", 70 * MINUTE, "done", "A-1", "1")
        self.person("Avery", 5 * MINUTE, "start", "A-1", "2")
        self.assertEqual(
            self.feed(), [("working", "A-1", [(["Avery"], "", 5), (["Olive"], "1 task finished", 70)])]
        )

    def test_an_issue_has_one_entry_however_far_apart_its_work_was(self):
        self.issue("A-1", "One", "Two", "Three", "Four")
        self.do(9 * HOUR, "done", "A-1", "1", "--agent", "Copilot")
        self.do(2 * HOUR, "done", "A-1", "2", "--agent", "Codex")
        self.do(HOUR, "done", "A-1", "3", "--agent", "Claude")
        self.do(30 * MINUTE, "done", "A-1", "4", "--agent", "Copilot")
        self.assertEqual(
            self.feed(),
            [
                (
                    "done",
                    "A-1",
                    [
                        (["Copilot"], "2 tasks finished", 30),
                        (["Claude"], "1 task finished", 60),
                        (["Codex"], "1 task finished", 120),
                    ],
                )
            ],
        )

    def test_a_crowded_entry_counts_the_people_it_does_not_name(self):
        self.issue("A-1", *[f"Task {number}" for number in range(6)])
        for number in range(6):
            self.person(f"Person {number}", (6 - number) * MINUTE, "done", "A-1", str(number + 1))
        [entry] = self.pictures()["feed"]["entries"]
        self.assertEqual((len(entry["lines"]), entry["others"]), (pictures.ACTORS, 2))

    def test_merged_pull_requests_say_so(self):
        self.issue("A-1", "One")
        self.do(2 * HOUR, "pr", "A-1", "example/portal#7", "merged", "--agent", "Codex")
        self.assertEqual(self.feed(), [("merged", "A-1", [(["Codex"], "1 pull request merged", 120)])])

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


DRAW = """
const fs = require("fs");
globalThis.window = {matchMedia: () => ({matches: process.argv[1] === "narrow", addEventListener() {}})};
globalThis.shapes = {};
globalThis.nameOf = (value) => value;
eval(fs.readFileSync(process.argv[2], "utf8"));
const {pictures} = window;
const to = {project: () => "", person: () => "", issue: () => "", pulls: () => "", projects: "", people: ""};
const time = (at) => "t" + at;
process.stdout.write(String(eval(process.argv[3])));
"""


@unittest.skipUnless(shutil.which("node"), "Requires Node.js to run the browser script")
class Drawing(unittest.TestCase):
    """What the browser draws from a made-up answer of the server."""

    def draw(self, expression, width="wide"):
        script = Path(web.__file__).with_name("static") / "pictures.js"
        return subprocess.run(
            ["node", "-e", DRAW, width, str(script), expression],
            capture_output=True,
            check=True,
            text=True,
        ).stdout

    def test_work_with_no_issue_is_listed_without_a_link(self):
        draw = (
            'pictures.feed({entries: [{key: null, title: "Work not linked to an issue", kind: "working", at: 9, '
            'text: "Running commands", others: 0, lines: [{kind: "working", at: 9, done: "", who: [{actor: "Codex", user: ""}]}]}], '
            'working: 0, more: 0}, {to: {issue: (key) => `data-issue="${key}"`, people: ""}, when: time, day: () => "Today"})'
        )
        drawn = self.draw(draw)
        self.assertIn("<b>Work not linked to an issue</b><small>Codex is working</small>", drawn)
        self.assertNotIn("data-issue", drawn)
        self.assertNotIn("null", drawn)

    def test_the_document_follows_the_order_on_screen(self):
        draw = 'pictures.columns("[projects]", "[people]", "[feed]")'
        self.assertEqual(
            re.findall(r"\[\w+\]", self.draw(draw, "narrow")), ["[projects]", "[feed]", "[people]"]
        )
        self.assertEqual(re.findall(r"\[\w+\]", self.draw(draw)), ["[projects]", "[people]", "[feed]"])

    def test_two_people_never_share_a_short_name(self):
        names = ["Person 00 Lantern", "Person 01 Lantern", "Robin Reyes", "Robin Sato", "Olive Tran"]
        rows = [dict(name=name, working=False, blocks=[]) for name in names]
        drawn = self.draw(
            f"pictures.people({json.dumps(dict(since=0, total=5, rows=rows))}, {{to, now: 9, hour: time, time}})"
        )
        self.assertEqual(
            re.findall(r"<span><b>([^<]*)</b><small>", drawn),
            ["Person 00 Lantern", "Person 01 Lantern", "Robin R.", "Robin S.", "Olive"],
        )

    def test_a_cut_off_name_opens_on_focus(self):
        rows = [dict(name="Person 00 Lantern", working=False, blocks=[])]
        drawn = self.draw(
            f"pictures.people({json.dumps(dict(since=0, total=1, rows=rows))}, {{to, now: 9, hour: time, time}})"
        )
        self.assertIn('<span class="who" tabindex="0"', drawn)
        style = Path(web.__file__).with_name("static").joinpath("pictures.css").read_text()
        opened = re.search(r"\n(\.dial:focus-visible b[^{]*)\{[^}]*-webkit-line-clamp: unset", style)[1]
        for part in (".dial", ".entry", ".aim", ".who"):
            self.assertIn(f"{part}:focus-visible b", opened)

    def words(self, name, draw):
        """Draw a picture, press its title and draw it again."""
        return self.draw(f"[{draw}, pictures.toggle('{name}'), {draw}].at(-1)")

    def test_the_projects_title_gives_the_facts_of_the_rings(self):
        data = dict(
            total=7,
            rows=[
                dict(
                    name="Portal",
                    state="needs_you",
                    text="5 questions",
                    marks=["held", "ended"],
                    questions=5,
                    stuck=1,
                    tally=[["ended", 1], ["held", 1]],
                )
            ],
        )
        drawn = self.words("projects", f"pictures.projects({json.dumps(data)}, to)")
        self.assertNotIn('class="ring"', drawn)
        said = " ".join(re.sub(r"<[^>]+>", " ", drawn).split())
        self.assertIn(
            "Portal 5 questions 1 stuck All tasks finished, delivery not recorded: 1 · Needs a look: 1",
            said,
        )
        self.assertIn("6 more projects", said)

    def test_the_people_title_gives_the_facts_of_the_lanes(self):
        block = dict(key="A-1", title="Guide", text="Write it", kind="worked", start=1, end=2)
        rows = [dict(name="Olive", working=True, blocks=[block])]
        data = dict(since=0, total=1, rows=rows)
        drawn = self.words(
            "people", f"pictures.people({json.dumps(data)}, {{to, now: 9, hour: time, time}})"
        )
        self.assertNotIn('class="lane"', drawn)
        said = " ".join(re.sub(r"<[^>]+>", " ", drawn).split())
        self.assertIn("Olive working Guide: Write it, worked, t1 to t2", said)

    def test_the_pull_request_title_gives_the_facts_of_the_road(self):
        stages = [
            dict(stage="draft", label="Draft", count=0, asked=0),
            dict(stage="review", label="In review", count=2, asked=1),
        ]
        drawn = self.words("pulls", f"pictures.pulls({json.dumps(stages)}, {{to}})")
        self.assertNotIn('class="road"', drawn)
        said = " ".join(re.sub(r"<[^>]+>", " ", drawn).split())
        self.assertIn("Draft: 0 pull requests In review: 2 pull requests, changes asked for on 1", said)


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

    def test_another_request_cannot_change_what_the_pictures_are_built_from(self):
        self.issue("A-1", "One")
        self.issue("B-1", "Two", project="Dispatch")
        self.do(HOUR, "done", "A-1", "1")
        self.do(HOUR, "done", "B-1", "1")
        cache = live_board.BoardCache()
        real = pictures.board

        def late(*args, **kwargs):
            # A request for one project uses the shared cache between the report and its pictures.
            with self.store() as store:
                live_board.read(store, "Riley", self.now, project="Dispatch", cache=cache)
            return real(*args, **kwargs)

        with patch.object(pictures, "board", late):
            found = self.pictures(board=cache)
        self.assertEqual(found["finished"]["total"], 2)
        self.assertEqual({entry["key"] for entry in found["feed"]["entries"]}, {"A-1", "B-1"})
        blocks = [block["key"] for row in found["people"]["rows"] for block in row["blocks"]]
        self.assertEqual(sorted(blocks), ["A-1", "B-1"])


# Enough of a page to open the answer dialog, save one answer and ask for the next question.
ANSWER = r"""
const fs = require("fs");
const listeners = [], made = {};
// A local page has no account names, as when shared.js runs in a browser.
globalThis.nameOf = (value) => value;
let html = "", focused = "", buttons = [];
const unescape = (text) => text.replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
function part(selector) {
  if (selector.startsWith("[data-") && !html.includes(selector.slice(1, -1))) return null;
  return made[selector] ??= {
    value: selector === "textarea" ? unescape(html.match(/<textarea[^>]*>([\s\S]*?)<\/textarea>/)[1]) : "",
    heard: {}, querySelector: part, focus() { focused = selector; }, addEventListener(type, run) { this.heard[type] = run; },
  };
}
const box = {setAttribute() {}, addEventListener() {}, showModal() { this.open = true; }, close() {}, querySelector: part,
  set innerHTML(value) { html = value; for (const name of Object.keys(made)) delete made[name]; }};
const button = (number, label, fill) => ({id: `answer-${number}-${label}`, focus() {}, closest() { return this; },
  dataset: {...(fill && {fill}), ask: JSON.stringify({key: `A-${number}`, task: 1, name: "Task", at: number,
    question: `Question ${number}?`, actor: "Codex", user: process.argv[3] || "Riley", viewer: "Riley", can: true})}});
const choices = (number) => [button(number, "yes", "Yes"), button(number, "no", "No"), button(number, "more")];
globalThis.window = {};
globalThis.WeakMap = WeakMap;
globalThis.document = {createElement: () => box, body: {append() {}}, querySelectorAll: () => buttons,
  getElementById: () => null, querySelector: () => null, addEventListener: (type, run) => listeners.push([type, run])};
globalThis.fetch = async () => ({ok: true});
globalThis.load = async () => { buttons = buttons.slice(3); };
eval(fs.readFileSync(process.argv[1], "utf8"));
const press = (target) => listeners.filter(([type]) => type === "click").forEach(([, run]) => run({target}));
const shown = () => ({question: html.match(/<blockquote>(.*?)<\/blockquote>/)[1], text: part("textarea").value, focused});
(async () => {
  buttons = [...choices(1), ...choices(2)];
  if (process.argv[2]) {
    press(buttons[5]);
    part("textarea").value = process.argv[2];
    part("textarea").oninput();
  }
  press(buttons[0]);
  if (process.argv[3]) return process.stdout.write(JSON.stringify({html}));
  await part("form").onsubmit({preventDefault() {}});
  part("[data-next]").heard.click();
  process.stdout.write(JSON.stringify(shown()));
})();
"""


CONFIRM = r"""
const fs = require("fs");
const heard = [], made = {};
let clock = 0, html = "", focused = "";
Object.defineProperty(globalThis, "performance", {value: {now: () => clock}, configurable: true});
const part = (selector) => made[selector] ??= {focus() { focused = selector; }};
const box = {setAttribute() {}, querySelector: part, showModal() { this.open = true; },
  addEventListener(type, run, options) { if (type === "close") heard.push([run, options?.once]); },
  close() { this.open = false; for (const [run, once] of [...heard]) { if (once) heard.splice(heard.findIndex((item) => item[0] === run), 1); run(); } },
  set innerHTML(value) { html = value; }};
globalThis.window = {};
globalThis.document = {createElement: () => box, body: {append() {}}, querySelectorAll: () => [], getElementById: () => null,
  querySelector: () => null, addEventListener() {}, activeElement: {focus() { focused = "the row button"; }}};
eval(fs.readFileSync(process.argv[1], "utf8"));
(async () => {
  let said;
  window.confirmFirst("Remove Tess?", "Remove Tess", "tess@example.com").then((sure) => { said = sure; });
  const found = {html, focused};
  const press = (detail) => part("[data-yes]").onclick({detail});
  clock = 100; press(1);
  clock = 900; press(2);
  found.open = box.open;
  press(1);
  await null;
  Object.assign(found, {said, closed: !box.open, back: focused});
  found.words = [window.answerWord("Which one?"), window.answerWord("Waiting for a test inbox")];
  process.stdout.write(JSON.stringify(found));
})();
"""


@unittest.skipUnless(shutil.which("node"), "Requires Node.js to run the browser script")
class Confirming(unittest.TestCase):
    def test_a_double_click_cannot_confirm_and_cancel_has_the_focus(self):
        script = Path(web.__file__).with_name("static") / "shared.js"
        run = subprocess.run(
            ["node", "-e", CONFIRM, str(script)], capture_output=True, check=True, text=True
        )
        found = json.loads(run.stdout)
        self.assertIn('<h2 id="answer-title">Remove Tess?</h2><p>tess@example.com</p>', found["html"])
        self.assertIn("Cancel", found["html"])
        self.assertEqual(found["focused"], "[data-close]")
        # A press in the first moment and the second of two clicks leave it open.
        self.assertEqual((found["open"], found["said"], found["closed"]), (True, True, True))
        self.assertEqual(found["back"], "the row button")
        self.assertEqual(found["words"], ["Answer", "Reply"])


@unittest.skipUnless(shutil.which("node"), "Requires Node.js to run the browser script")
class Answering(unittest.TestCase):
    def next_question(self, draft=""):
        script = Path(web.__file__).with_name("static") / "shared.js"
        run = subprocess.run(
            ["node", "-e", ANSWER, str(script), draft], capture_output=True, check=True, text=True
        )
        return json.loads(run.stdout)

    def test_the_next_question_opens_with_no_answer_chosen(self):
        self.assertEqual(
            self.next_question(), {"question": "Question 2?", "text": "", "focused": "textarea"}
        )

    def test_the_title_does_not_say_that_somebody_else_must_answer(self):
        script = Path(web.__file__).with_name("static") / "shared.js"
        run = subprocess.run(
            ["node", "-e", ANSWER, str(script), "", "priya@example.com"],
            capture_output=True,
            check=True,
            text=True,
        )
        html = json.loads(run.stdout)["html"]
        self.assertIn('<h2 id="answer-title">Answer Codex</h2>', html)
        self.assertIn("<p>A-1 · #1 Task · Codex works for priya@example.com</p>", html)

    def test_the_next_question_keeps_what_was_typed_for_it(self):
        self.assertEqual(
            self.next_question("Not before Friday"),
            {"question": "Question 2?", "text": "Not before Friday", "focused": "textarea"},
        )


if __name__ == "__main__":
    unittest.main()
