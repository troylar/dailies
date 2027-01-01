"""The Issues, Projects, one-project and People pages. Expected results are written by hand here."""

import json
import re
from pathlib import Path
from unittest.mock import patch

from dailies import live_board, pages, seen, settings, web
from tests.test_live_board import DAY, HOUR, MINUTE, BoardCase

STATIC = Path(web.__file__).with_name("static")


class PagesCase(BoardCase):
    def ask(self, query, etag=None, status=200, **changes):
        with patch("time.time", return_value=self.now):
            found, self.tag, data = web.view(self.path, query, etag, False, **changes)
        self.assertEqual(found, status, data)
        return data

    def groups(self, query):
        """Give each group as its name, its count and the names of the rows it sent."""
        return [
            (group["id"], group["count"], [row.get("key") or row["name"] for row in group["rows"]])
            for group in self.ask(query)["groups"]
        ]

    def one_of_each(self):
        self.issue("ASK", "Pick a format")
        self.do(3 * HOUR, "wait", "ASK", "1", "Which format?", "--on", "Riley", "--agent", "Codex")
        self.issue("STUCK", project="Billing")
        self.do(3 * DAY, "add", "STUCK", "Check", "--test")
        self.do(HOUR, "result", "STUCK", "1", "fail", "Two tests fail")
        self.issue("WORK", "Draft", "Review")
        self.do(5 * MINUTE, "start", "WORK", "1")
        self.issue("HOLD", "Send")
        self.do(HOUR, "wait", "HOLD", "1", "Vendor reply", "--on", "Priya")
        self.issue("CALM", "Look")
        self.do(3 * HOUR, "start", "CALM", "1")
        self.issue("NEXT", "One", "Two")
        self.do(2 * DAY, "done", "NEXT", "1")
        self.issue("TODO", "First step")
        self.issue("REST", "Later")
        self.do(DAY, "pause", "REST")
        self.issue("OVER", "Ship")
        self.do(2 * DAY, "stages", "OVER", "Released")
        self.do(DAY, "done", "OVER", "1")
        self.do(DAY, "stage", "OVER", "Released")


class Statuses(PagesCase):
    def test_every_issue_has_one_status_and_urgent_ones_come_first(self):
        self.one_of_each()
        report = self.ask("view=issues")
        self.assertEqual(
            [(g["id"], g["label"], [(r["key"], r["text"]) for r in g["rows"]]) for g in report["groups"]],
            [
                ("needs_you", "Needs you", [("ASK", "Which format?")]),
                ("stuck", "Stuck", [("STUCK", "Check · Two tests fail")]),
                ("waiting", "Waiting", [("HOLD", "Waiting for Priya: Vendor reply")]),
                ("working", "Working", [("WORK", "Draft")]),
                ("quiet", "Quiet", [("CALM", "Look")]),
                ("next", "Next up", [("NEXT", "1 task left")]),
                ("todo", "Not started", [("TODO", "1 task left")]),
                ("paused", "Paused", [("REST", "Paused")]),
                ("done", "Done", [("OVER", "Delivered")]),
            ],
        )
        self.assertEqual((report["issues"], report["open"], report["done"], report["total"]), (9, 8, 2, 11))
        self.assertEqual(report["states"], dict.fromkeys(pages.STATES, 1))
        self.assertEqual((report["waiting"], report["viewer"]), (1, "Riley"))
        self.assertEqual(report["projects"], ["Billing", "Portal"])

    def test_now_issues_projects_and_people_count_the_same_state(self):
        self.issue("BOTH", "Pick", project="Billing")
        self.do(3 * DAY, "add", "BOTH", "Check", "--test")
        self.do(3 * HOUR, "wait", "BOTH", "1", "Which format?", "--on", "Riley", "--agent", "Codex")
        self.do(HOUR, "result", "BOTH", "2", "fail", "Two tests fail")
        self.do(MINUTE, "begin", "BOTH", "Unit tests", "--agent", "Copilot")
        self.issue("HELD", "Send", "Draft")
        self.do(HOUR, "wait", "HELD", "1", "Vendor reply", "--on", "Priya")
        self.do(MINUTE, "start", "HELD", "2")

        def states(view):
            return {r["key"]: r["state"] for g in self.ask(view)["groups"] for r in g["rows"]}

        self.assertEqual(states("view=issues"), dict(BOTH="needs_you", HELD="waiting"))
        with self.store() as store:
            now = live_board.read(store, "Riley", self.now)["now"]
        counts = now["counts"]
        self.assertEqual((counts["needs_you"], counts["stuck"], counts["waiting"]), (1, 0, 1))
        self.assertEqual([(row["key"], row["state"]) for row in now["items"]], [("HELD", "waiting")])
        projects = {r["name"]: r["state"] for g in self.ask("view=projects")["groups"] for r in g["rows"]}
        self.assertEqual(projects, dict(Billing="needs_you", Portal="waiting"))
        found = {r["name"]: r for g in self.ask("view=people")["groups"] for r in g["rows"]}
        # Somebody else on the issue is shown its state, and stays grouped by what they do.
        self.assertEqual(
            (found["Copilot"]["state"], found["Copilot"]["items"][0]["state"]), ("working", "needs_you")
        )
        self.assertEqual(
            (found["Riley"]["state"], found["Riley"]["items"][0]["state"]), ("working", "waiting")
        )
        self.assertNotIn("doing", found["Riley"]["items"][0])

    def test_a_person_with_a_failure_has_stuck_work(self):
        self.issue("FAIL", project="Billing")
        self.do(3 * DAY, "add", "FAIL", "Check", "--test")
        self.do(HOUR, "result", "FAIL", "1", "fail", "Two tests fail")
        for number in range(pages.SHORT + 1):
            self.issue(f"GO-{number:02}", "Task")
            self.do(MINUTE, "start", f"GO-{number:02}", "1", "--user", f"Person {number:02}")
        groups = {g["id"]: g["label"] for g in self.ask("view=people")["groups"]}
        self.assertEqual(groups["stuck"], "Has stuck work")

    def test_a_list_agrees_with_now_and_with_the_page_of_the_issue(self):
        self.one_of_each()
        listed = {
            row["key"]: (row["state"], row["text"])
            for group in self.ask("view=issues")["groups"]
            for row in group["rows"]
        }
        for key, expected in listed.items():
            with self.subTest(key=key):
                found = self.ask("view=work&key=" + key)["issue"]["standing"]
                self.assertEqual((found["state"], found["text"]), expected)
        with self.store() as store:
            now = live_board.read(store, "Riley", self.now)["now"]
        for row in now["items"]:
            with self.subTest(now=row["key"]):
                self.assertEqual(listed[row["key"]][0], row["state"])

    def test_the_oldest_request_comes_first(self):
        for key, ago in (("NEW", HOUR), ("OLD", 5 * HOUR)):
            self.issue(key, "Pick")
            self.do(ago, "wait", key, "1", "Which?", "--on", "riley", "--agent", "Codex")
        self.assertEqual(self.groups("view=issues"), [("needs_you", 2, ["OLD", "NEW"])])


class IssueLists(PagesCase):
    def many(self, count, prefix="A", **changes):
        for number in range(1, count + 1):
            self.issue(f"{prefix}-{number:02}", "Task", **changes)

    def test_a_short_list_is_shown_whole(self):
        self.many(20)
        self.issue("GO", "Task")
        self.do(MINUTE, "start", "GO", "1")
        [working, todo] = self.ask("view=issues")["groups"]
        self.assertEqual((working["id"], todo["count"], len(todo["rows"])), ("working", 20, 0))
        self.assertFalse(self.ask("view=issues")["full"])

    def test_long_groups_open_in_steps(self):
        self.many(23)
        self.issue("GO", "Task")
        self.do(MINUTE, "start", "GO", "1")
        for query, rows in (("", 0), ("&open=todo:1", 23), ("&state=todo", 23)):
            with self.subTest(query=query):
                group = self.ask("view=issues" + query)["groups"][-1]
                self.assertEqual((group["id"], group["count"], len(group["rows"])), ("todo", 23, rows))
        self.assertEqual(self.ask("view=issues&state=todo")["counts"], dict(working=1, todo=23))
        # Two rows are shown rather than hidden behind a button.
        rows = [dict(state="working")] * 12
        self.assertEqual(len(pages.cut("a", "A", rows, 0, full=False, closed=False)["rows"]), 12)
        self.assertEqual(len(pages.cut("a", "A", rows * 2, 0, full=False, closed=False)["rows"]), 10)
        self.assertEqual(len(pages.cut("a", "A", rows * 5, 1, full=False, closed=True)["rows"]), 50)

    def test_each_press_shows_more_of_a_group_that_opened_by_itself(self):
        self.many(105)
        for query in ("", "&state=todo"):
            for presses, rows in (("", 50), ("&open=todo:1", 100), ("&open=todo:2", 105)):
                with self.subTest(query=query, presses=presses):
                    [group] = self.ask("view=issues" + query + presses)["groups"]
                    self.assertEqual(len(group["rows"]), rows)

    def test_filters(self):
        self.one_of_each()
        for query, keys in (
            ("q=stuck", ["STUCK"]),
            ("project=Billing", ["STUCK"]),
            ("status=paused", ["REST"]),
            ("delivery=delivered", ["OVER"]),
            ("q=nothing-like-this", []),
        ):
            with self.subTest(query=query):
                found = self.groups("view=issues&" + query)
                self.assertEqual([key for _, _, rows in found for key in rows], keys)

    def test_orders(self):
        self.issue("B-1", "Task", project="Zebra", ago=4 * DAY)
        self.issue("A-1", "Task", project="Apple", ago=3 * DAY)
        self.issue("C-1", "Task", project="Mango", ago=2 * DAY)
        self.do(DAY, "roadmap", "A-1", "--due", "2026-02-01")
        self.do(3 * DAY, "roadmap", "B-1", "--due", "2026-01-20")
        for order, keys in (
            ("oldest", ["B-1", "C-1", "A-1"]),
            ("project", ["A-1", "C-1", "B-1"]),
            ("due", ["B-1", "A-1", "C-1"]),
        ):
            with self.subTest(order=order):
                self.assertEqual(self.groups("view=issues&sort=" + order), [("todo", 3, keys)])
        [row] = [r for r in self.ask("view=issues")["groups"][0]["rows"] if r["key"] == "A-1"]
        self.assertEqual(row["due"], "2026-02-01")
        self.do(0, "settings", settings.PRIORITY, "pinned", "--issue", "C-1")
        self.do(0, "settings", settings.PRIORITY, "deprioritized", "--issue", "B-1")
        self.assertEqual(self.groups("view=issues&sort=project"), [("todo", 3, ["C-1", "A-1", "B-1"])])
        # A planned order is the team's, so a personal choice does not change it.
        self.assertEqual(self.groups("view=issues&sort=due"), [("todo", 3, ["B-1", "A-1", "C-1"])])

    def test_bad_requests_say_what_is_wrong(self):
        self.issue("A-1", "Task")
        for query, message in (
            ("view=issues&state=odd", "Unknown status."),
            ("view=issues&open=todo", "Invalid group."),
            ("view=issues&open=todo:-1", "Invalid group."),
            ("view=issues&delivery=odd", "Unknown delivery filter."),
            ("view=issues&sort=odd", "Unknown issue order."),
            ("view=issues&project=Nowhere", "No issues in this project."),
            ("view=people&kind=odd", "Unknown kind."),
            ("view=project", "Choose a project."),
        ):
            with self.subTest(query=query):
                self.assertEqual(self.ask(query, status=400)["error"], message)

    def test_an_unchanged_page_is_not_sent_again(self):
        self.issue("A-1", "Task")
        self.ask("view=issues")
        self.assertIsNone(self.ask("view=issues", self.tag, 304))
        self.do(MINUTE, "done", "A-1", "1")
        self.ask("view=issues", self.tag)

    def test_nothing_recorded_yet(self):
        self.assertEqual(self.ask("view=issues"), dict(projects=[], demo=False))
        self.assertFalse(self.path.exists())

    def test_a_cached_reading_gives_the_same_list(self):
        self.one_of_each()
        with web.server(self.path, 0, False) as http:
            daily = http.daily
        self.assertEqual(self.ask("view=issues", daily=daily)["groups"], self.ask("view=issues")["groups"])

    def test_personal_choices(self):
        self.issue("A-1", "Task")
        self.do(0, "settings", "appearance", "dark")
        report = self.ask("view=issues")
        self.assertEqual(report["settings"]["appearance"]["value"], "dark")
        self.assertTrue(report["priorityEnabled"])
        with patch.object(settings, "read", side_effect=pages.Error("Damaged")):
            report = self.ask("view=issues")
        self.assertNotIn("settings", report)
        self.assertFalse(report["priorityEnabled"])
        with patch.object(web.sharing, "state", return_value=([dict(project="Portal")], None)):
            self.assertEqual(self.ask("view=more")["publicationPauses"], [dict(project="Portal")])

    def test_a_change_by_somebody_else_is_new(self):
        self.issue("A-1", "Task")
        root = seen.folder(self.path, self.source(), "Riley")
        with patch.object(seen, "changed", side_effect=lambda place, key, revision: place == root):
            self.assertTrue(self.ask("view=issues")["groups"][0]["rows"][0]["unread"])

    def source(self):
        with self.store() as store:
            return store.db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]


class Projects(PagesCase):
    def line(self, name):
        rows = [row for group in self.ask("view=projects")["groups"] for row in group["rows"]]
        return next((row["state"], row["text"]) for row in rows if row["name"] == name)

    def test_a_project_takes_the_status_of_its_most_urgent_issue(self):
        self.one_of_each()
        self.issue("OLD", "Task", project="Archive", ago=20 * DAY)
        self.issue("END", "Task", project="Ended")
        self.do(2 * DAY, "stages", "END", "Released")
        self.do(DAY, "done", "END", "1")
        self.do(DAY, "stage", "END", "Released")
        self.issue("NEW", "Task", project="Fresh")
        self.assertEqual(
            self.groups("view=projects"),
            [
                ("look", 2, ["Portal", "Billing"]),
                ("moving", 1, ["Fresh"]),
                ("calm", 1, ["Archive"]),
                ("done", 1, ["Ended"]),
            ],
        )
        self.assertEqual(self.groups("view=projects&q=arch"), [("calm", 1, ["Archive"])])
        self.assertEqual(self.groups("view=projects&state=done"), [("done", 1, ["Ended"])])

    def test_one_line_says_why(self):
        self.issue("ASK", "Pick")
        self.do(3 * HOUR, "wait", "ASK", "1", "Which?", "--on", "Riley", "--agent", "Codex")
        self.assertEqual(
            self.line("Portal"), ("needs_you", "Codex is waiting for your answer on Title of ASK")
        )
        self.issue("TWO", "Pick")
        self.do(3 * HOUR, "wait", "TWO", "1", "Which?", "--on", "Riley", "--agent", "Codex")
        self.assertEqual(self.line("Portal"), ("needs_you", "2 issues are waiting for your answer"))
        self.issue("WORK", "Draft", project="Billing")
        self.do(MINUTE, "start", "WORK", "1")
        self.assertEqual(self.line("Billing"), ("working", "Riley is working on Title of WORK"))
        self.issue("MORE", "Draft", project="Billing")
        self.do(MINUTE, "start", "MORE", "1", "--user", "Sam")
        self.assertRegex(self.line("Billing")[1], "^Title of (WORK|MORE), and 1 more$")
        self.issue("HOLD", "Send", project="Post")
        self.do(HOUR, "wait", "HOLD", "1", "Vendor reply", "--on", "Priya")
        self.assertEqual(self.line("Post"), ("waiting", "Title of HOLD: Waiting for Priya: Vendor reply"))
        self.assertEqual(pages.names([]), "Somebody")

    def test_one_project(self):
        self.one_of_each()
        report = self.ask("view=project&project=Billing")
        self.assertEqual(
            (report["name"], report["issues"], report["done"], report["total"]), ("Billing", 1, 0, 1)
        )
        self.assertEqual([group["id"] for group in report["groups"]], ["stuck"])
        self.assertEqual((report["milestones"], report["unplanned"]), ([], 0))
        self.do(HOUR, "done", "NEXT", "2")
        report = self.ask("view=project&project=Portal")
        self.assertEqual([row["key"] for row in report["finished"]["issues"]], ["NEXT"])
        self.assertEqual(report["period"]["label"], "since 6 PM yesterday")


class People(PagesCase):
    def people(self, query=""):
        report = self.ask("view=people" + query)
        return {row["name"]: row for group in report["groups"] for row in group["rows"]}

    def test_people_and_assistants_with_what_they_are_on(self):
        self.one_of_each()
        self.do(4 * MINUTE, "begin", "WORK", "Unit tests", "--agent", "Copilot")
        report = self.ask("view=people")
        self.assertEqual(
            [(g["id"], g["count"]) for g in report["groups"]], [("person", 1), ("assistant", 2)]
        )
        self.assertEqual((report["kinds"], report["asking"]), (dict(person=1, assistant=2), 1))
        found = self.people()
        self.assertEqual(
            [(item["state"], item["key"]) for item in found["Codex"]["items"]], [("needs_you", "ASK")]
        )
        self.assertIn(("working", "WORK", "Copilot: Unit tests"), self.items(found["Riley"]))
        self.assertIn(("stuck", "STUCK", "Check · Two tests fail"), self.items(found["Riley"]))
        self.assertEqual(self.items(found["Copilot"]), [("working", "WORK", "Unit tests, for Riley")])
        self.assertEqual(list(self.people("&kind=assistant")), ["Codex", "Copilot"])
        self.assertEqual(list(self.people("&q=copilot")), ["Copilot"])
        self.assertEqual(list(self.people("&state=needs_you")), ["Codex"])
        self.do(2 * MINUTE, "start", "WORK", "2", "--user", "Sam")
        self.issue("PAIR", project="Shared")
        self.do(3 * DAY, "add", "PAIR", "Check", "--test")
        self.do(2 * HOUR, "note", "PAIR", "Looked too", "--user", "Sam")
        self.do(HOUR, "result", "PAIR", "1", "fail", "Broken")
        self.do(HOUR, "note", "PAIR", "Asked around", "--user", "Priya")

    def items(self, row):
        return [(item["state"], item["key"], item["text"]) for item in row["items"]]

    def test_somebody_quiet_for_a_month_leaves_the_list(self):
        self.issue("OLD", "Task", ago=40 * DAY)
        self.do(39 * DAY, "done", "OLD", "1", "--user", "Sam")
        self.issue("NEW", "Task")
        self.do(3 * DAY, "session", "NEW", "start", "s1", "--agent", "Codex")
        self.do(2 * DAY, "session", "NEW", "end", "s1", "--agent", "Codex")
        found = self.people()
        self.assertNotIn("Sam", found)
        self.assertEqual(found["Riley"]["state"], "idle")
        # Closed work asks nothing of anybody.
        self.do(DAY, "pause", "NEW")
        self.assertEqual({row["state"] for row in self.people().values()}, {"idle"})

    def test_a_tool_call_without_an_issue(self):
        self.issue("A-1", "Task")
        call = dict(provider="Codex", text="Ran the tests", at=self.now - MINUTE)
        with patch.object(live_board, "recent_tools", return_value={None: [call]}):
            self.assertEqual(self.items(self.people()["Codex"]), [("working", None, "Ran the tests")])

    def test_many_people_are_grouped_by_status(self):
        self.issue("A-1", *(f"Task {number}" for number in range(21)))
        for number in range(21):
            self.do(MINUTE, "start", "A-1", str(number + 1), "--user", f"Person {number:02}")
        report = self.ask("view=people")
        self.assertEqual(
            [(g["id"], g["count"], len(g["rows"])) for g in report["groups"]][0], ("working", 21, 10)
        )
        self.assertFalse(report["full"])


class Page(PagesCase):
    def test_the_words_match_the_script(self):
        script = (STATIC / "pages.js").read_text(encoding="utf-8")
        labels = re.search("const stateLabels = {(.*?)};", script)[1]
        self.assertEqual(dict(re.findall(r'(\w+): "(.*?)"', labels)), pages.LABELS)
        offline = (Path(__file__).resolve().parents[1] / "tools/demo_offline.js").read_text(
            encoding="utf-8"
        )
        labels = re.search("const issueLabels = {(.*?)};", offline, re.S)[1]
        self.assertEqual(dict(re.findall(r'(\w+): "(.*?)"', labels)), pages.LABELS)

    def test_both_pages_have_the_same_menu(self):
        for name in ("index.html", "now.html"):
            page = (STATIC / name).read_text(encoding="utf-8")
            menu = re.search('<nav class="views".*?</nav>', page, re.S)[0]
            self.assertEqual(
                re.findall(r">(\w+)</(?:a|button)>", menu), ["Now", "Projects", "People", "More"]
            )

    def test_both_pages_are_ready_before_the_first_paint(self):
        shared = (STATIC / "shared.css").read_text(encoding="utf-8")
        fonts = re.findall(r'url\("(.*?)"\)', shared)
        self.assertEqual(shared.count("font-display: block"), len(fonts))
        for name in ("index.html", "now.html"):
            head = (STATIC / name).read_text(encoding="utf-8").partition("</head>")[0]
            self.assertEqual(re.findall(r'rel="preload" href="(.*?)"', head), fonts)
            # The start script waits for the shared styles and runs before the body exists.
            self.assertLess(head.index("/shared.css"), head.index('<script src="/start.js">'))

    def test_every_control_that_the_script_needs_is_on_the_page(self):
        page = (STATIC / "index.html").read_text(encoding="utf-8")
        known = set(re.findall(r'id="([\w-]+)"', page))
        self.assertLessEqual({"callout", "chips", "controls", "crumb", "headline", "subline"}, known)
        self.assertEqual(len(re.findall(r' id="', page)), len(known))

    def test_ten_times_the_work_stays_small(self):
        with self.store() as store:
            for number in range(300):
                key, project = f"BIG-{number}", f"Project {number % 60:02}"
                title = f"Issue {number} with a long name " + "that keeps going " * 6
                store.write(
                    key, "plan", f"Person {number % 50}", title=title, project=project, now=self.now - DAY
                )
                store.write(key, "add", f"Person {number % 50}", name="Task", now=self.now - DAY)
        for view in ("issues", "projects", "people", "more", "project&project=Project 00"):
            with self.subTest(view=view):
                self.assertLess(len(json.dumps(self.ask("view=" + view))), 60_000)
        self.assertEqual(self.ask("view=issues")["counts"], dict(todo=300))
