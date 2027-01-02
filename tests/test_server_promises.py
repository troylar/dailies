"""Promises, who may see one that nobody has confirmed, and where one stands."""

import io
import json
import sqlite3
import unittest
from contextlib import closing, redirect_stdout

from dailies.tracker import Error

try:
    from dailies.server import cli, operations, sqlite_chain, sqlite_journal, sqlite_visibility
    from dailies.server.access import Refused
    from dailies.server.roles import Role
    from dailies.server.sqlite_projects import close_silent
    from tests.server_kit import OWNER
    from tests.test_server_steps import STEPS, Team
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

HIDDEN = "Not shown: waiting for somebody to confirm it"
WORDS = "The import fix"


class Promising(Team):
    """Pat promises. Max manages. Dana is another member, and her assistant holds a key."""

    def setUp(self):
        super().setUp()
        self.access.set_role(self.olive, "pat@example.com", "Portal", Role.MEMBER, "Pat")
        self.pat = self.access.act_as("pat@example.com")
        self.pats_key = self.access.use_key(self.access.add_key(self.pat, "pats", ["Portal"])[1])
        self.ci = self.access.use_key(
            self.access.add_key(self.olive, "ci", ["Portal"], results_only=True)[1]
        )
        self.ask("create_issue", key="B-2", title="Other", tasks=["Two"])

    def promise(self, caller=None, **more):
        given = dict(what=WORDS, by="pat@example.com", to="dana@example.com", issues=["A-1"]) | more
        return self.ask("promise", caller or self.key, **given)["promise"]

    def listed(self, caller=None, **arguments):
        return [row["what"] for row in self.ask("promises", caller, **arguments)["promises"]]

    def readers(self):
        """Who may see an unconfirmed promise, and who may not."""
        see = [("the person who promised", self.pat), ("a manager", self.max)]
        blind = [
            ("another member", self.dana),
            ("the key that proposed it", self.key),
            ("the promiser's key", self.pats_key),
        ]
        return see, blind


class Proposed(Promising):
    def person(self, caller):
        return self.access.describe(caller)[0].id

    def setUp(self):
        super().setUp()
        self.id = self.promise()

    def test_a_key_only_proposes_and_two_people_see_it(self):
        see, blind = self.readers()
        for name, who in see:
            with self.subTest(name):
                self.assertEqual(self.listed(who), [WORDS])
                shown = self.ask("show_promise", who, promise=self.id)["promise"]
                self.assertFalse(shown["confirmed"])
        for name, who in blind:
            with self.subTest(name):
                self.assertEqual(self.listed(who), [])
                self.assertEqual(self.listed(who, issue="A-1"), [])
                with self.assertRaisesRegex(Error, "no promise with that ID"):
                    self.ask("show_promise", who, promise=self.id)
        for operation, arguments in (
            ("promises", {}),
            ("show_promise", dict(promise=self.id)),
            ("journal", {}),
        ):
            with self.subTest(operation), self.assertRaises(Refused):
                self.ask(operation, self.ci, **arguments)

    def test_the_journal_shows_the_others_only_that_something_is_there(self):
        see, blind = self.readers()
        for name, who in see:
            with self.subTest(name):
                rows = self.ask("journal", who)["entries"]
                self.assertEqual(
                    [row["data"]["what"] for row in rows if row["kind"] == "promise.proposed"], [WORDS]
                )
        for name, who in blind:
            with self.subTest(name):
                last = self.ask("journal", who)["entries"][-1]
                self.assertEqual(set(last), {"number", "received", "sentence", "hidden"})
                self.assertEqual(last["sentence"], HIDDEN)
                about = self.ask("journal", who, issue="A-1")["entries"]
                self.assertNotIn(HIDDEN, [row["sentence"] for row in about])
                self.assertNotIn(WORDS, json.dumps(about + [last]))

    def test_pages_full_of_placeholders_skip_and_repeat_nothing(self):
        for number in range(6):
            self.promise(what=f"Hidden {number}")
        self.ask("ci_result", source_id="1", result="passed", issue="A-1")
        for newest in (False, True):
            for issue in (None, "A-1"):
                with self.subTest(newest=newest, issue=issue):
                    extra = dict(issue=issue) if issue else {}
                    whole = self.ask("journal", self.dana, newest=newest, **extra)["entries"]
                    paged, place = [], {}
                    while True:
                        page = self.ask("journal", self.dana, newest=newest, limit=2, **extra, **place)
                        paged += page["entries"]
                        if page["next"] is None:
                            break
                        self.assertEqual(len(page["entries"]), 2)
                        place = {"before" if newest else "after": page["next"]}
                    self.assertEqual(paged, whole)
                    hidden = sum(row["sentence"] == HIDDEN for row in paged)
                    self.assertEqual(hidden, 0 if issue else 7)

    def test_a_correction_of_a_hidden_entry_stays_hidden_too(self):
        target = next(
            r for r in self.ask("journal", self.max)["entries"] if r["kind"] == "promise.proposed"
        )
        entry = dict(
            kind="correction",
            sentence=f"{WORDS} was worded wrong",
            actor=dict(type="person", name="max"),
            source="person",
            basis="stated",
            corrects=target["entry"],
            data=dict(set=dict(sentence="Reworded")),
        )
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            added = sqlite_journal.add(db, self.portal.id, entry, self.server.time)
        rows = self.ask("journal", self.dana)["entries"]
        self.assertEqual([row["sentence"] for row in rows[-2:]], [HIDDEN, HIDDEN])
        self.assertNotIn(added["entry"], json.dumps(rows))
        # corrected_by applies the same rule itself, for any later read that asks about an entry.
        with closing(sqlite3.connect(self.file)) as db:
            for viewer, expected in (
                (sqlite_visibility.Viewer("dana@example.com", False, False, self.person(self.dana)), {}),
                (
                    sqlite_visibility.Viewer("pat@example.com", False, False, self.person(self.pat)),
                    {target["entry"]: [added["entry"]]},
                ),
            ):
                self.assertEqual(sqlite_journal.corrections(db, viewer, [target["entry"]]), expected)
        see, blind = self.readers()
        for name, who in blind:
            for issue in ({}, dict(issue="A-1")):
                with self.subTest(name, **issue):
                    found = json.dumps(self.ask("journal", who, newest=True, **issue))
                    self.assertNotIn(added["entry"], found)
                    self.assertNotIn(target["entry"], found)
        for name, who in see:
            with self.subTest(name):
                rows = {row["entry"]: row for row in self.ask("journal", who)["entries"]}
                self.assertEqual(rows[target["entry"]]["corrected_by"], [added["entry"]])
                history = self.ask("show_promise", who, promise=self.id)["promise"]["history"]
                self.assertEqual(history[0]["corrected_by"], [added["entry"]])
        self.check()

    def test_once_confirmed_everyone_who_reads_the_project_sees_it(self):
        with self.assertRaisesRegex(Error, "Only a person"):
            self.ask("confirm_promise", self.pats_key, promise=self.id)
        with self.assertRaisesRegex(Error, "no promise with that ID"):
            self.ask("confirm_promise", self.dana, promise=self.id)
        self.ask("confirm_promise", self.pat, promise=self.id)
        self.assertEqual(self.ask("confirm_promise", self.max, promise=self.id)["result"], "already so")
        _, blind = self.readers()
        for name, who in blind:
            with self.subTest(name):
                self.assertEqual(self.listed(who), [WORDS])
                sentences = [row["sentence"] for row in self.ask("journal", who)["entries"]]
                self.assertNotIn(HIDDEN, sentences)
        with self.assertRaisesRegex(Refused, "pat@example.com or a manager"):
            self.ask("change_promise", self.dana, promise=self.id, date="2027-02-01")

    def test_one_withdrawn_before_anybody_confirmed_stays_hidden(self):
        self.ask("withdraw_promise", self.pat, promise=self.id)
        self.assertEqual(self.listed(self.dana), [])
        sentences = [row["sentence"] for row in self.ask("journal", self.dana)["entries"]]
        self.assertEqual(sentences[-2:], [HIDDEN, HIDDEN])
        self.assertTrue(self.ask("show_promise", self.max, promise=self.id)["promise"]["withdrawn"])
        with self.assertRaisesRegex(Error, "withdrawn"):
            self.ask("confirm_promise", self.pat, promise=self.id)

    def test_the_server_command_shows_the_placeholder(self):
        def run(*words):
            out = io.StringIO()
            with redirect_stdout(out):
                cli.main(["--settings", str(self.server.home / "settings.toml"), *words])
            return out.getvalue()

        listed = run("--as", "dana@example.com", "project", "journal", "Portal")
        self.assertIn(HIDDEN, listed)
        self.assertNotIn(WORDS, listed)
        self.assertIn(WORDS, run("--as", OWNER, "project", "journal", "Portal"))


class Promises(Promising):
    def test_a_person_who_may_confirm_makes_one_that_counts_at_once(self):
        self.promise(self.pat, date="2027-03-01", meeting="Monday planning")
        row = self.ask("promises", self.dana)["promises"][0]
        self.assertEqual(
            (row["confirmed"], row["date"], row["meeting"], row["late"], row["issues"]),
            (True, "2027-03-01", "Monday planning", False, ["A-1"]),
        )

    def test_an_empty_project_has_none(self):
        self.work.add(self.olive, "New")
        self.assertEqual(self.work.promises(self.olive, "New"), dict(promises=[], next=None))
        with self.assertRaisesRegex(Error, "no promise with that ID"):
            self.work.show_promise(self.olive, "New", "p-none")

    def test_a_change_to_the_same_words_and_date_adds_nothing(self):
        uid = self.promise(self.pat, date="2027-03-01")
        found = self.ask("change_promise", self.pat, promise=uid, what=WORDS, date="2027-03-01")
        self.assertEqual(found["result"], "already so")

    def test_what_is_refused(self):
        for needle, change in (
            ("one line", dict(what="two\nlines")),
            ("date", dict(date="next week")),
            ("on this project", dict(by="nobody@example.com")),
            ("1 to 20", dict(issues=[])),
            ("Unknown issue", dict(issues=["Z-9"])),
            ("credential", dict(what="password=hunter2x9")),
        ):
            with self.subTest(needle), self.assertRaisesRegex(Error, needle):
                self.promise(**change)

    def test_the_same_promise_sent_twice_is_one(self):
        given = dict(what=WORDS, to="dana@example.com", issues=["A-1"])
        first = self.ask("promise", self.pats_key, uid="once", **given)
        self.assertEqual(self.ask("promise", self.pats_key, uid="once", **given), first)
        self.assertEqual(self.listed(self.pat), [WORDS])

    def test_lists_are_paged_and_narrowed(self):
        self.promise(self.pat, what="One")
        self.promise(self.pat, what="Two", to="The client", issues=["B-2", "A-1"])
        self.promise(self.max, what="Three", by="max@example.com", issues=["B-2"])
        first = self.ask("promises", limit=2)
        self.assertEqual([row["what"] for row in first["promises"]], ["One", "Two"])
        self.assertEqual(self.listed(after=first["next"], limit=2), ["Three"])
        self.assertEqual(self.listed(self.dana, mine="to me"), ["One", "Three"])
        self.assertEqual(self.listed(self.pat, mine="by me"), ["One", "Two"])
        self.assertEqual(self.listed(issue="B-2"), ["Two", "Three"])
        self.assertEqual(self.listed(self.pat, issue="B-2", mine="by me"), ["Two"])
        about = self.ask("journal", issue="B-2")["entries"]
        self.assertEqual(sum(row["kind"] == "promise.made" for row in about), 2)

    def test_the_old_date_stays_and_late_is_worked_out_when_read(self):
        uid = self.promise(self.pat, date="2027-01-10")
        self.server.time += 40 * 86400
        self.assertTrue(self.ask("show_promise", promise=uid)["promise"]["late"])
        self.ask("change_promise", self.max, promise=uid, date="2027-12-01", what="The import fix, whole")
        shown = self.ask("show_promise", promise=uid)["promise"]
        self.assertEqual(
            (shown["late"], shown["date"], shown["what"]), (False, "2027-12-01", "The import fix, whole")
        )
        self.assertEqual([row["date"] for row in shown["history"]], ["2027-01-10", "2027-12-01"])
        self.ask("change_promise", self.pat, promise=uid, date="none")
        self.assertIsNone(self.ask("show_promise", promise=uid)["promise"]["date"])
        self.ask("withdraw_promise", self.pat, promise=uid)
        with self.assertRaisesRegex(Error, "withdrawn"):
            self.ask("change_promise", self.pat, promise=uid, date="2027-05-01")

    def test_a_change_sent_again_does_not_undo_a_newer_one(self):
        uid = self.promise(self.pat, date="2027-01-10")
        april = dict(promise=uid, date="2027-04-01")
        first = self.ask("change_promise", self.pat, uid="april", **april)
        self.ask("change_promise", self.pat, promise=uid, date="2027-05-01")
        self.assertEqual(self.ask("change_promise", self.pat, uid="april", **april), first)
        self.assertEqual(self.ask("show_promise", promise=uid)["promise"]["date"], "2027-05-01")
        with self.assertRaisesRegex(Error, "already used"):
            self.ask("change_promise", self.pat, uid="april", promise=uid, date="2027-06-01")
        self.assertEqual(
            self.ask("withdraw_promise", self.pat, uid="off", promise=uid)["result"], "withdrawn"
        )
        self.assertEqual(
            self.ask("withdraw_promise", self.pat, uid="off", promise=uid)["result"], "withdrawn"
        )

    def test_the_promises_made_to_somebody_are_counted_without_telling_each(self):
        for number in range(2):
            self.promise(self.pat, what=f"Due {number}", date="2027-01-10")
        self.promise(what="Only proposed")
        self.server.time += 40 * 86400
        found = self.work.promised_to(self.dana, "Portal")
        self.assertEqual([(row["late"], row["withdrawn"]) for row in found], [(True, False)] * 2)

    def test_a_change_without_a_request_id_is_made_each_time(self):
        uid = self.promise(self.pat, date="2027-01-10")
        done = self.work.decide_promise(self.pat, "Portal", "change", promise=uid, date="2027-04-01")
        self.assertEqual(done["result"], "changed")

    def test_where_it_stands_comes_from_records(self):
        self.ask("set_steps", self.max, steps=STEPS)
        self.ask("add_tasks", issue="A-1", tasks=["Check it"], test=True)
        uid = self.promise(self.pat, issues=["A-1", "B-2"], date="2027-03-01")
        moved = self.ask("move_issue", self.pats_key, issue="A-1", to="Build")
        self.ask("change_task", self.pats_key, issue="A-1", task="2", action="fail", text="Two rows lost")
        bad = self.ask("ci_result", self.ci, source_id="7:1", result="failed", name="tests", issue="A-1")
        self.ask("ci_result", self.ci, source_id="7:2", result="passed", name="lint", issue="A-1")
        self.ask("run_start", self.pats_key, run="r1", name="unit tests", issue="A-1", total=40)
        found = self.ask("show_promise", promise=uid)
        first, second = found["issues"]
        self.assertEqual((first["key"], second["key"]), ("A-1", "B-2"))
        self.assertEqual((first["step"]["label"], first["step_entry"]), ("Build", moved["entry"]))
        self.assertIsNone(second["step"])
        results = {row["name"]: row for row in first["results"]}
        self.assertEqual(
            {name: row["result"] for name, row in results.items()},
            {"Check it": "failed", "tests": "failed", "lint": "passed"},
        )
        self.assertEqual(results["tests"]["entry"], bad["entry"])
        self.assertEqual([(run["what"], run["quiet"]) for run in first["running"]], [("unit tests", False)])
        self.assertTrue(first["running"][0]["entry"])
        self.assertEqual([task["name"] for task in first["tasks_left"]], ["One", "Check it"])
        self.server.time += 900
        later = self.ask("show_promise", promise=uid)["issues"][0]
        self.assertTrue(later["running"][0]["quiet"])
        # A run that never reported back, then did: the corrected result is the one shown.
        self.server.time += 90000
        close_silent(self.settings.folder, self.access.clock)
        self.ask("run_finish", self.pats_key, run="r1", result="failed")
        shown = self.ask("show_promise", promise=uid)["issues"][0]
        unit = next(row for row in shown["results"] if row["name"] == "unit tests")
        self.assertEqual((unit["result"], len(unit["corrected_by"]), shown["running"]), ("failed", 1, []))

    def test_an_older_result_that_arrives_late_does_not_replace_a_newer_one(self):
        uid = self.promise(self.pat)
        self.server.time += 7200
        self.ask("ci_result", source_id="2", result="passed", name="tests", issue="A-1")
        self.ask("ci_result", source_id="1", age=3600, result="failed", name="tests", issue="A-1")
        results = self.ask("show_promise", promise=uid)["issues"][0]["results"]
        self.assertEqual([row["result"] for row in results], ["passed"])

    def test_everything_done_is_not_late(self):
        self.ask("set_steps", self.max, steps=STEPS)
        uid = self.promise(self.pat, date="2027-01-01")
        self.server.time += 86400 * 3
        self.assertTrue(self.ask("show_promise", promise=uid)["promise"]["late"])
        self.ask("move_issue", issue="A-1", to="Released")
        self.assertFalse(self.ask("show_promise", promise=uid)["promise"]["late"])

    def test_changed_tables_are_repaired_and_can_be_made_again(self):
        uid = self.promise(self.pat)
        self.ask("ci_result", source_id="2", result="passed", name="tests", issue="A-1")
        self.check()
        for statement, table in (
            ("UPDATE promise SET confirmed=0", "promise"),
            ("DELETE FROM promise_issue", "promise_issue"),
            ("UPDATE issue_latest SET number=1", "issue_latest"),
        ):
            with self.subTest(statement):
                self.assertEqual(self.assert_repaired(statement, table), 1)
        before = self.ask("show_promise", promise=uid)["issues"]
        self.sql("DROP TABLE issue_latest")
        sqlite_chain.seal(self.file, self.portal.id)
        self.assertEqual(self.ask("show_promise", promise=uid)["issues"], before)
        self.check()
        self.assertTrue(operations.BY_NAME["confirm_promise"].person_only)


if __name__ == "__main__":
    unittest.main()
