"""The promise pages: their two requests, and what they say. Expectations are written by hand."""

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from dailies.server import operations, sqlite_promises, web
    from dailies.server.roles import Role
    from dailies.server.sqlite_projects import Projects
    from tests.test_server_web import Web
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

STATIC = Path(web.__file__).parent.parent / "static"
# The page's script without a document only offers its functions.
RUN = """
const fs = require("fs"), vm = require("vm");
globalThis.window = {};
vm.runInThisContext(fs.readFileSync(process.argv[1], "utf8"));
const pages = window.promisePages;
const input = JSON.parse(process.argv[3]);
process.stdout.write(JSON.stringify(vm.runInThisContext(process.argv[2])));
"""
NOW = "2027-03-10T09:10:00Z"


def run(expression, given, zone="UTC"):
    found = subprocess.run(
        ["node", "-e", RUN, str(STATIC / "promises.js"), expression, json.dumps(given)],
        capture_output=True,
        check=True,
        text=True,
        env=dict(os.environ, TZ=zone),
    )
    return json.loads(found.stdout)


def result(name="tests", state="passed", finished="2027-03-10T02:11:00Z", **more):
    return dict(
        name=name,
        entry="e",
        kind="test.finished",
        result=state,
        sentence="",
        finished=finished,
        received=finished,
        corrected_by=[],
        **more,
    )


def running(quiet=False, heard="2027-03-10T09:09:00Z"):
    return dict(
        run="r",
        issue="A-1",
        who=dict(type="agent", name="Pat", **{"for": dict(name="Pat")}),
        what="the fix",
        started="2027-03-10T08:55:00Z",
        last_heard=heard,
        quiet=quiet,
        progress=None,
        entry="e",
    )


def issue(meaning="active", label="Build", **more):
    step = None if meaning is None else dict(id="s", label=label, meaning=meaning, removed=False)
    found = dict(
        key="A-1",
        title="Import",
        step=step,
        since="2027-03-09T09:00:00Z" if step else None,
        step_entry="e",
        results=[],
        running=[],
        tasks_left=[],
        tasks_left_total=0,
        steps=[dict(label=label, meaning=meaning, at="2027-03-09T09:00:00Z")] if step else [],
        steps_to_come=[],
        step_doubt=None,
        finished=None,
    )
    return found | more


def answer(*issues, date="2027-03-11", withdrawn=False, confirmed=True):
    history = [
        dict(
            number=1,
            entry="e",
            kind="promise.made",
            at="2027-03-08T10:00:00Z",
            by="Pat",
            what="The import fix",
            date=date,
            corrected_by=[],
        )
    ]
    if withdrawn:
        history.append(dict(history[0], number=2, kind="promise.withdrawn", at="2027-03-09T10:00:00Z"))
    return dict(
        now=NOW,
        promise=dict(
            promise="p-1",
            what="The import fix",
            by="Pat",
            to="Dana",
            date=date,
            late=False,
            meeting=None,
            confirmed=confirmed,
            withdrawn=withdrawn,
            issues=[found["key"] for found in issues],
            history=history,
        ),
        issues=list(issues),
    )


def view(given, zone="UTC"):
    return run("pages.view(input)", given, zone)


@unittest.skipUnless(shutil.which("node"), "needs Node")
class Words(unittest.TestCase):
    def test_the_headline_comes_from_the_steps_only(self):
        cases = {
            "Released": answer(issue("done", "Released")),
            "Not ready yet": answer(issue("done", "Released"), issue(key="B-2")),
            "Withdrawn": answer(issue("done", "Released"), withdrawn=True),
        }
        for headline, given in cases.items():
            with self.subTest(headline):
                self.assertEqual(view(given)["headline"], headline)
        for missing, why in (
            (answer(issue(None)), "A-1 is not on a step."),
            (answer(), "No issue is linked to it."),
            (answer(issue(None, key="B-2"), issue()), "B-2 is not on a step."),
        ):
            with self.subTest(why):
                found = view(missing)
                self.assertEqual(found["headline"], "We can’t tell yet")
                self.assertIn(why, found["sentence"])

    def test_the_sentence_says_when_it_is_due_and_what_is_wrong(self):
        broken = issue(results=[result(state="failed")], running=[running()])
        found = view(answer(broken))
        self.assertEqual(
            found["sentence"],
            "Due tomorrow. One check failed at 2:11 AM, and Pat’s agent is working on it.",
        )
        self.assertEqual(
            found["short"], "Due tomorrow. One check failed, and Pat’s agent is working on it."
        )
        late = view(answer(issue(), date="2027-03-08"))
        self.assertEqual(
            late["sentence"], "It was due Monday, March 8, and is 2 days late. Build since yesterday."
        )
        done = view(answer(issue("done", "Released"), date="2027-03-10"))
        self.assertEqual(done["sentence"], "Released yesterday, a day early.")
        self.assertEqual(done["row"]["sub"], "Yesterday, a day early")
        self.assertEqual(done["left"], [])
        gone = view(answer(issue(), withdrawn=True))
        self.assertEqual(gone["sentence"], "Pat withdrew it yesterday.")
        self.assertIn("Not confirmed yet.", view(answer(issue(), confirmed=False))["sentence"])

    def test_how_we_know_puts_what_is_wrong_first_and_the_promise_last(self):
        broken = issue(
            results=[result(state="failed"), result("lint", finished="2027-03-10T03:00:00Z")],
            running=[running(), running(quiet=True, heard="2027-03-10T08:58:00Z")],
            step_doubt=dict(at="2027-03-10T02:04:00Z", tasks=3),
        )
        lines = [row["line"] for row in view(answer(broken))["how"]]
        self.assertEqual(
            lines,
            [
                "No word from Pat’s agent since 8:58 AM",
                "One automatic check failed",
                "The step may be out of date",
                "Pat’s agent is working on it",
                "The other automatic checks passed",
                "The step is Build",
                "Pat promised it for Thursday",
            ],
        )

    def test_quiet_gives_the_last_time_heard_and_claims_nothing_else(self):
        broken = issue(results=[result(state="failed")], running=[running(True, "2027-03-10T08:58:00Z")])
        found = view(answer(broken))
        self.assertTrue(found["quiet"])
        self.assertIn("No word since 8:58 AM from Pat’s agent.", found["sentence"])
        self.assertEqual(found["how"][-2]["key"], "step-A-1")
        self.assertNotRegex(json.dumps(found), "(?i)told|notified|fixing")

    def test_nobody_is_named_as_fixing_a_check_and_nobody_only_with_no_run_open(self):
        broken = [result(state="failed")]
        for runs, note in (([running()], ""), ([running(True)], ""), ([], "Nobody is on it")):
            with self.subTest(note=note, runs=len(runs)):
                found = view(answer(issue(results=broken, running=runs)))
                self.assertEqual(found["left"][0], dict(title="Fix the failed check", note=note))
        working = view(answer(issue(results=broken, running=[running()])))["how"][1]
        self.assertEqual(working["details"][0]["strong"], "Started the fix")

    def test_today_is_the_readers_day_and_late_waits_for_it_to_end(self):
        # 8 PM on Thursday in New York, and Friday morning in Tokyo and UTC.
        cases = {
            "America/New_York": ("Due tomorrow.", "Due today."),
            "Asia/Tokyo": ("Due today.", "It was due Thursday, March 11, and is 1 day late."),
            "UTC": ("Due today.", "It was due Thursday, March 11, and is 1 day late."),
        }
        for zone, expected in cases.items():
            for date, words in zip(("2027-03-12", "2027-03-11"), expected, strict=True):
                with self.subTest(zone=zone, date=date):
                    given = answer(issue(), date=date)
                    given["now"] = "2027-03-12T01:00:00Z"
                    # The server's own flag is by its day, and does not count here.
                    given["promise"]["late"] = date == "2027-03-11"
                    self.assertTrue(view(given, zone)["sentence"].startswith(words))

    def test_an_old_page_is_asked_for_again_and_says_when_it_is_too_old(self):
        found = run(
            "input.map(([now, seen, tried]) => pages.pace(now, seen, tried))",
            [[29999, 1, 0], [30000, 1, 0], [45001, 1, 30000], [45002, 1, 30000], [90000, 0, 60000]],
        )
        self.assertEqual([row["ask"] for row in found], [False, True, False, False, True])
        self.assertEqual([row["stale"] for row in found], [False, False, False, True, False])

    def test_a_step_in_doubt_says_so_and_asks_the_promiser(self):
        doubted = issue(step_doubt=dict(at="2027-03-10T02:04:00Z", tasks=3))
        found = view(answer(doubted))
        self.assertIn(
            "The step says Build, but all 3 tasks were finished at 2:04 AM. Pat needs to check it.",
            found["sentence"],
        )
        self.assertEqual(found["left"], [dict(title="Check the step", note="Pat")])

    def test_one_or_two_tasks_are_not_counted_with_all(self):
        for count, said in ((1, "the task was"), (2, "both tasks were")):
            with self.subTest(count=count):
                doubted = issue(step_doubt=dict(at="2027-03-10T02:04:00Z", tasks=count))
                found = view(answer(doubted))
                self.assertIn(f"The step says Build, but {said} finished at 2:04 AM.", found["sentence"])
                self.assertIn(f"{said[0].upper()}{said[1:]} finished", json.dumps(found))

    def test_each_task_left_is_said_as_it_stands(self):
        states = ("waiting", "active", "failed", "suspended", "todo")
        left = [
            dict(task=number, name=state, status=state, entry="e", since=None)
            for number, state in enumerate(states)
        ]
        found = view(answer(issue(tasks_left=left, tasks_left_total=len(left))))
        said = [row["note"].split(" · ")[-1] for row in found["left"][: len(states)]]
        self.assertEqual(said, ["Waiting", "Working", "Stuck", "Paused", "Not started"])

    def test_the_answer_gives_the_strip_and_who_finished(self):
        full = issue(
            steps=[
                dict(label="Backlog", meaning="not started", at="2027-03-08T09:00:00Z"),
                dict(label="Build", meaning="active", at="2027-03-09T09:00:00Z"),
            ],
            steps_to_come=[dict(label="Released", meaning="done")],
            finished=dict(at="2027-03-10T02:04:00Z", tasks=3, by=running()["who"]),
        )
        found = view(answer(full))
        strip = found["strips"][0]
        self.assertEqual([step["label"] for step in strip["past"]], ["Backlog", "Build"])
        self.assertEqual([step["seconds"] for step in strip["past"]], [86400, 87000])
        self.assertEqual(strip["next"], [dict(label="Released", small="Due Thursday")])
        self.assertIn("Pat’s agent says the code is finished", [row["line"] for row in found["how"]])
        self.assertEqual(found["left"], [dict(title="Released", note="Due tomorrow")])

    def test_several_issues_each_get_a_named_strip(self):
        found = view(answer(issue(), issue(key="B-2", title="Export")))
        self.assertEqual([strip["name"] for strip in found["strips"]], ["Import", "Export"])

    def test_a_part_that_was_not_recorded_is_left_out_and_only_web_links_are_links(self):
        def part(link):
            return {"from": dict(tool="Claude", branch="fix", link=link)}

        found = run("input.map(pages.source)", [part("https://github.com/x/y"), part("javascript:a()"), {}])
        self.assertEqual(
            found,
            [
                dict(
                    words="Claude · branch fix", link=dict(href="https://github.com/x/y", host="github.com")
                ),
                dict(words="Claude · branch fix", link=None),
                None,
            ],
        )

    def test_labels_never_overlap(self):
        # A step of a few minutes, twelve steps and long labels.
        boxes = [dict(x=x, w=150) for x in (0, 2, 4, 60, 120, 200, 300, 420, 500, 640, 700, 830)]
        placed = run("pages.place(input, 840)", boxes)
        rows = {}
        for box, spot in zip(boxes, placed, strict=True):
            self.assertGreaterEqual(spot["x"], 0)
            self.assertLessEqual(spot["x"] + box["w"], 840)
            rows.setdefault(spot["row"], []).append((spot["x"], spot["x"] + box["w"]))
        for spans in rows.values():
            ordered = sorted(spans)
            for (_, end), (start, _) in zip(ordered, ordered[1:], strict=False):
                self.assertGreaterEqual(start - end, 8)

    def test_the_page_never_turns_words_into_markup(self):
        script = (STATIC / "promises.js").read_text(encoding="utf-8")
        self.assertNotRegex(script, "innerHTML|insertAdjacentHTML|outerHTML|document\\.write|eval\\(")
        page = (STATIC / "promises.html").read_text(encoding="utf-8")
        self.assertNotRegex(page, "<script>|style=| on\\w+=")


class Requests(Web):
    def setUp(self):
        super().setUp()
        self.olive = self.owner()
        for name in ("Alpha", "Beta"):
            self.olive.post("/api/projects", dict(name=name))
        # A person's name is set when they are first added.
        for name, project in (("mia", "Alpha"), ("dana", "Beta")):
            email = f"{name}@example.com"
            self.access.set_role(self.terminal, email, project, Role.MEMBER, name.title())
        self.mia = self.person("mia", Role.MEMBER, "Alpha", "Beta")
        self.dana = self.person("dana", Role.MEMBER, "Beta")
        self.projects = Projects(self.access, self.server.settings.folder)
        self.mias = self.access.act_as("mia@example.com")
        self.sent = 0

    def promise(self, project, what, date=None, to="dana@example.com"):
        self.sent += 1
        key = f"{project[0]}-{self.sent}"
        self.projects.call(self.mias, project, "create_issue", dict(key=key, title=what, tasks=["One"]))
        return self.projects.promise(
            self.mias,
            project,
            f"id-{self.sent}",
            what=what,
            by="mia@example.com",
            to=to,
            date=date,
            issues=[key],
        )["promise"]

    def listed(self, browser, **query):
        reply = browser.get("/api/promises", **query)
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()

    def test_the_list_holds_what_was_promised_to_me_with_the_soonest_first(self):
        self.promise("Beta", "No date")
        self.promise("Beta", "Later", "2099-05-01")
        self.promise("Beta", "Sooner", "2099-01-01")
        self.promise("Beta", "Late", "2000-01-01")
        self.promise("Beta", "For somebody else", to="pat@example.com")
        found = self.listed(self.dana)
        self.assertEqual(
            [row["promise"]["what"] for row in found["promises"]], ["Late", "Sooner", "Later", "No date"]
        )
        self.assertEqual((found["viewer"], found["team"], found["next"]), ("Dana", True, None))
        self.assertEqual(self.listed(self.mia)["promises"], [])

    def test_only_the_promises_on_the_page_are_told_in_full(self):
        for number in range(web.PROMISES + 3):
            self.promise("Beta", f"Number {number}", "2000-01-01")
        with patch.object(sqlite_promises, "_told", wraps=sqlite_promises._told) as told:
            found = self.listed(self.dana)
        self.assertEqual(
            (len(found["promises"]), found["next"], told.call_count), (web.PROMISES, 1, web.PROMISES)
        )
        self.assertTrue(all(row["promise"]["late"] for row in found["promises"]))

    def test_the_list_is_paged(self):
        for number in range(web.PROMISES + 2):
            self.promise("Beta", f"Number {number}", f"2099-01-{number + 1:02}")
        first = self.listed(self.dana)
        self.assertEqual((len(first["promises"]), first["next"]), (web.PROMISES, 1))
        second = self.listed(self.dana, page="1")
        self.assertEqual([row["promise"]["what"] for row in second["promises"]], ["Number 6", "Number 7"])
        self.assertIsNone(second["next"])
        self.assertEqual(self.dana.get("/api/promises", page="x").status_code, 400)

    def test_one_promise_is_found_in_any_project_the_reader_may_see(self):
        seen = self.promise("Beta", "Mine")
        hidden = self.promise("Alpha", "Not for Dana")
        found = self.dana.get("/api/promise", promise=seen).json()
        self.assertEqual(found["promise"]["what"], "Mine")
        self.assertEqual(found["issues"][0]["tasks_left_total"], 1)
        for uid in (hidden, "p-000000000000"):
            reply = self.dana.get("/api/promise", promise=uid)
            self.assertEqual(reply.status_code, 400)
            self.assertIn("no promise with that ID", reply.json()["error"])
        self.assertEqual(self.server.browser().get("/api/promise", promise=seen).status_code, 401)

    def test_a_project_that_cannot_be_read_is_said_and_not_taken_for_a_missing_promise(self):
        uid = self.promise("Beta", "Mine")
        beta = next(p for p in self.access.projects(self.terminal) if p.name == "Beta")
        (self.server.settings.folder / "projects" / f"{beta.id}.db").unlink()
        reply = self.dana.get("/api/promise", promise=uid)
        self.assertEqual(reply.status_code, 400)
        self.assertIn("missing", reply.json()["error"])

    def test_no_address_goes_to_these_pages_only_display_names(self):
        uid = self.promise("Beta", "Tell nobody@elsewhere.example and dana@example.com")
        for reply in (self.dana.get("/api/promises"), self.dana.get("/api/promise", promise=uid)):
            self.assertNotIn("@", reply.text)
            self.assertNotIn("names", reply.json())
        found = self.dana.get("/api/promise", promise=uid).json()
        self.assertEqual(found["promise"]["what"], "Tell a team member and Dana")
        self.assertEqual((found["promise"]["by"], found["promise"]["to"]), ("Mia", "Dana"))

    def test_a_name_that_two_people_share_loses_the_address_beside_it(self):
        names = {"a@example.com": "Sam (a@example.com)"}
        self.assertEqual(web._shown(["a@example.com."], names), ["Sam."])

    def viewer(self, project="Beta"):
        email = "vera@example.com"
        self.access.set_role(self.terminal, email, project, Role.VIEWER, "Vera")
        return self.person("vera", Role.VIEWER, project)

    def test_a_viewer_reads_their_own_promises_and_has_nowhere_else_to_go(self):
        vera = self.viewer()
        mine = self.promise("Beta", "Mine, ask dana@example.com", to="vera@example.com")
        other = self.promise("Beta", "Not mine")
        self.assertIs(vera.get("/api/session").json()["view_only"], True)
        self.assertIs(self.dana.get("/api/session").json()["view_only"], False)
        found = self.listed(vera)
        self.assertEqual([row["promise"]["promise"] for row in found["promises"]], [mine])
        self.assertEqual((found["viewer"], found["team"]), ("Vera", False))
        one = vera.get("/api/promise", promise=mine)
        self.assertEqual(one.status_code, 200, one.text)
        for reply in (vera.get("/api/promises"), one):
            self.assertNotIn("@", reply.text)
            self.assertNotIn('"from"', reply.text)
        self.assertEqual(vera.get("/api/promise", promise=other).status_code, 400)
        for path in ("/api/projects", "/api/work", "/api/people", "/api/v1/show_promise"):
            self.assertEqual(vera.get(path).status_code, 403, path)
        self.assertIn('id="out"', vera.get("/promises").text)
        self.assertEqual(vera.post("/api/sign-out", {}).status_code, 200)
        self.assertTrue(vera.get("/api/promises").json()["signed_out"])

    def test_removing_a_viewer_ends_what_an_open_page_can_ask_for(self):
        vera = self.viewer()
        uid = self.promise("Beta", "Mine", to="vera@example.com")
        self.assertEqual(vera.get("/api/promise", promise=uid).status_code, 200)
        self.access.drop_role(self.terminal, "vera@example.com", "Beta")
        self.assertEqual(vera.get("/api/promise", promise=uid).status_code, 400)
        self.assertEqual(self.listed(vera)["promises"], [])

    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_the_page_says_the_same_from_a_real_answer_to_both(self):
        vera = self.viewer()
        uid = self.promise("Beta", "Mine", to="vera@example.com")
        for tool, more in (("run_start", dict(name="unit tests")), ("ci_result", dict(result="failed"))):
            given = dict(issue="B-1", run="r1") if tool == "run_start" else dict(issue="B-1", source_id="1")
            self.projects.operate(self.mias, "Beta", tool, given | more, operations.Sent(tool))
        both = [view(who.get("/api/promise", promise=uid).json()) for who in (vera, self.dana)]
        for found in both:
            self.assertEqual(found["headline"], "We can’t tell yet")
            self.assertIn("B-1 is not on a step.", found["sentence"])
            self.assertIn("Mia is working on it", [row["line"] for row in found["how"]])
        self.assertEqual(*[[row["key"] for row in found["how"]] for found in both])

    def test_the_page_is_served_and_team_menus_lead_to_it(self):
        for path in ("/promises", "/promises/p-123456789012", "/promises/no/such.page"):
            reply = self.dana.get(path)
            self.assertEqual(reply.status_code, 200)
            self.assertIn('id="promises"', reply.text)
            self.assertIn("default-src 'none'", reply.headers["content-security-policy"])
        for path in ("/", "/now", "/project"):
            self.assertIn('<a href="/promises">Promises</a>', self.dana.get(path).text)


if __name__ == "__main__":
    unittest.main()
