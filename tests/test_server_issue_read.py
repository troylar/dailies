"""One issue's newest results, without paging through the whole project."""

import io
import json
import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from unittest.mock import patch

from dailies.tracker import Error

try:
    from dailies.server import cli, journal, operations, sqlite_chain, sqlite_journal
    from dailies.server.access import Refused
    from tests.server_kit import OWNER
    from tests.test_server_backups import Home
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None


class IssueRead(Home):
    def setUp(self):
        super().setUp()
        self.portal = next(p for p in self.access.projects(self.olive) if p.name == "Portal")
        self.file = self.settings.folder / "projects" / f"{self.portal.id}.db"
        self.work.call(self.olive, "Portal", "create_issue", dict(key="B-2", title="Other", tasks=["Two"]))

    def ask(self, operation, caller=None, /, **arguments):
        self.server.time += 1
        sent = operations.Sent(f"{operation}-{self.server.time}")
        return self.work.operate(caller or self.olive, "Portal", operation, arguments, sent)

    def result(self, source_id, issue="A-1", outcome="passed"):
        return self.ask("ci_result", source_id=source_id, result=outcome, name="tests", issue=issue)

    def read(self, **arguments):
        return self.ask("journal", **arguments)

    def sources(self, page):
        return [row["source_id"] for row in page["entries"] if row["source_id"]]

    def correct(self, target, **changes):
        entry = dict(
            kind="correction",
            sentence="That was wrong",
            actor=dict(type="person", name="olive"),
            source="person",
            basis="stated",
            corrects=target,
            data=dict(set=changes or dict(result="failed")),
        )
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            return sqlite_journal.add(db, self.portal.id, entry, self.server.time)

    def test_one_issue_has_its_task_changes_and_its_results_and_nothing_else(self):
        self.result("1")
        self.result("2", issue="B-2")
        self.ask("change_task", issue="A-1", task="1", action="start")
        page = self.read(issue="A-1")
        self.assertEqual({row["issue"]["key"] for row in page["entries"]}, {"A-1"})
        kinds = [row["kind"] for row in page["entries"]]
        self.assertEqual(kinds, ["issue.created", "task.added", "ci.finished", "task.started"])
        self.assertIsNone(page["next"])

    def test_newest_first_pages_do_not_move_when_entries_arrive(self):
        for number in range(1, 6):
            self.result(str(number))
        first = self.read(issue="A-1", newest=True, limit=2)
        self.assertEqual(self.sources(first), ["5", "4"])
        self.result("6")
        second = self.read(issue="A-1", newest=True, limit=2, before=first["next"])
        self.assertEqual(self.sources(second), ["3", "2"])
        last = self.read(issue="A-1", newest=True, limit=10, before=second["next"])
        self.assertEqual(self.sources(last), ["1"])
        self.assertIsNone(last["next"])

    def test_newest_first_works_for_the_whole_project_and_oldest_first_for_one_issue(self):
        for number in range(1, 4):
            self.result(str(number))
        self.assertEqual(self.sources(self.read(newest=True, limit=2)), ["3", "2"])
        first = self.read(issue="A-1", limit=3)
        rest = self.read(issue="A-1", after=first["next"])
        self.assertEqual(self.sources(first) + self.sources(rest), ["1", "2", "3"])

    def test_the_two_places_to_continue_from_do_not_mix(self):
        for arguments in (dict(newest=True, after=3), dict(before=3), dict(newest=False, before=3)):
            with self.subTest(arguments), self.assertRaisesRegex(Error, "newest"):
                self.read(**arguments)

    def test_a_correction_comes_with_its_issue_and_the_entry_says_so(self):
        target = self.result("1")
        self.result("2", issue="B-2")
        first = self.correct(target["entry"])
        second = self.correct(first["entry"], result="unknown")
        history = self.read(issue="A-1")["entries"][0]
        third = self.correct(history["entry"], sentence="Was made elsewhere")
        for newest in (False, True):
            with self.subTest(newest=newest):
                rows = {row["entry"]: row for row in self.read(issue="A-1", newest=newest)["entries"]}
                self.assertLessEqual({first["entry"], second["entry"], third["entry"]}, set(rows))
                self.assertEqual(rows[target["entry"]]["corrected_by"], [first["entry"]])
                self.assertEqual(rows[first["entry"]]["corrected_by"], [second["entry"]])
                self.assertEqual(rows[history["entry"]]["corrected_by"], [third["entry"]])
                self.assertEqual(rows[second["entry"]]["corrected_by"], [])
        # A result says it was corrected even when the correction is on a later page.
        page = self.read(issue="A-1", limit=3)
        self.assertEqual(page["entries"][-1]["corrected_by"], [first["entry"]])
        others = self.read(issue="B-2")["entries"]
        self.assertFalse([row for row in others if row["kind"] == "correction"])

    def test_a_correction_that_moves_a_result_shows_on_both_issues(self):
        target = self.result("1")
        moved = self.correct(target["entry"], issue=dict(key="B-2", id="x"))
        for issue in ("A-1", "B-2"):
            with self.subTest(issue):
                found = {row["entry"] for row in self.read(issue=issue)["entries"]}
                self.assertLessEqual({target["entry"], moved["entry"]}, found)

    def test_runs_of_one_issue(self):
        self.ask("run_start", run="a", name="unit tests", issue="A-1")
        self.ask("run_start", run="b", name="unit tests", issue="B-2")
        self.ask("run_start", run="c", name="unit tests")
        self.assertEqual([row["run"] for row in self.ask("runs", issue="A-1")["runs"]], ["a"])
        self.assertEqual(len(self.ask("runs")["runs"]), 3)

    def test_an_issue_is_refused_exactly_as_show_issue_refuses_it(self):
        _, key = self.access.add_key(self.olive, "laptop2", ["Portal"])
        _, ci = self.access.add_key(self.olive, "ci", ["Portal"], results_only=True)
        _, other = self.access.add_key(self.olive, "field", ["Field"])

        def said(caller, operation, **arguments):
            with self.assertRaises((Error, Refused)) as found:
                self.ask(operation, caller, **arguments)
            return type(found.exception), str(found.exception)

        for who, caller, issue in (
            ("unknown issue", self.access.use_key(key), "Z-9"),
            ("another project's key", self.access.use_key(other), "A-1"),
            ("a results-only key", self.access.use_key(ci), "A-1"),
        ):
            for operation in ("journal", "runs"):
                with self.subTest(who, operation=operation):
                    expected = said(caller, "show_issue", issue=issue)
                    self.assertEqual(said(caller, operation, issue=issue), expected)
        with self.assertRaises(Refused):
            self.ask("journal", self.access.use_key(ci))

    def test_the_address_takes_newest_as_true_or_false(self):
        self.result("1")
        self.result("2")
        secret = self.access.add_key(self.olive, "runner", ["Portal"])[1]
        headers = {"Authorization": f"Bearer {secret}"}
        browser = self.server.browser()

        def get(query):
            reply = browser.request("GET", f"/api/v1/journal?project=Portal&{query}", headers=headers)
            return reply.status_code, json.loads(reply.text)

        status, page = get("issue=A-1&newest=true&limit=1")
        self.assertEqual((status, self.sources(page)), (200, ["2"]))
        status, page = get(f"issue=A-1&newest=true&limit=1&before={page['next']}")
        self.assertEqual((status, self.sources(page)), (200, ["1"]))
        status, refused = get("newest=yes")
        self.assertEqual(status, 400)
        self.assertIn("true or false", refused["error"])

    def test_the_server_command_reads_one_issue_and_marks_what_was_corrected(self):
        target = self.result("1")
        self.correct(target["entry"])

        def run(*words):
            out = io.StringIO()
            with redirect_stdout(out):
                found = cli.main(
                    ["--settings", str(self.server.home / "settings.toml"), "--as", OWNER, *words]
                )
            self.assertIsNone(found, out.getvalue())
            return out.getvalue()

        fields = json.dumps(dict(issue="A-1", newest=True, limit=1))
        page = json.loads(run("call", "journal", "--project", "Portal", "--with", fields))
        self.assertEqual([row["kind"] for row in page["entries"]], ["correction"])
        listed = run("project", "journal", "Portal")
        self.assertEqual(listed.count("(corrected later)"), 1)

    def check(self):
        return self.work.check_history(self.olive, "Portal")

    def sql(self, statement):
        with closing(sqlite3.connect(self.file)) as db, db:
            return db.execute(statement).fetchall()

    def varied(self):
        """History, results, and corrections of a result, of a correction, of history and of an issue."""
        target = self.result("1")
        self.result("2", issue="B-2")
        first = self.correct(target["entry"])
        self.correct(first["entry"], issue=dict(key="B-2", id="x"))
        self.correct(self.read(issue="A-1")["entries"][0]["entry"], sentence="Was made elsewhere")
        self.ask("change_task", issue="A-1", task="1", action="start")

    def listed(self):
        return [self.sources(self.read(issue=issue)) for issue in ("A-1", "B-2")]

    def test_the_history_check_finds_the_list_by_issue_complete(self):
        self.varied()
        self.check()

    def test_hiding_or_moving_an_entry_in_the_list_by_issue_fails_the_check(self):
        self.varied()
        number = self.sql("SELECT min(number) FROM journal_issue WHERE issue='B-2'")[0][0]
        for name, statement in (
            ("hidden", f"DELETE FROM journal_issue WHERE issue='B-2' AND number={number}"),
            ("added", f"INSERT INTO journal_issue VALUES ('C-3',{number})"),
            ("moved", f"UPDATE journal_issue SET issue='A-1' WHERE issue='B-2' AND number={number}"),
            ("all gone", "DELETE FROM journal_issue"),
            ("no table", "DROP TABLE journal_issue"),
        ):
            with self.subTest(name):
                whole = self.file.read_bytes()
                self.sql(statement)
                with self.assertRaisesRegex(Error, "list of entries by issue"):
                    self.check()
                self.file.write_bytes(whole)
        self.check()

    def test_a_file_made_before_the_list_is_filled_in_when_it_is_next_chained(self):
        self.varied()
        expected = self.listed()
        rows = self.sql("SELECT issue,number FROM journal_issue ORDER BY 1,2")
        for again in (lambda: sqlite_chain.seal(self.file, self.portal.id), lambda: self.result("3")):
            with self.subTest(again=again):
                self.sql("DROP TABLE journal_issue")
                again()
                self.check()
        self.assertLessEqual(set(rows), set(self.sql("SELECT issue,number FROM journal_issue")))
        for found, before in zip(self.listed(), expected, strict=True):
            self.assertEqual(found[: len(before)], before)

    def test_a_chained_correction_of_nothing_fails_the_check(self):
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            sqlite_journal.add(db, self.portal.id, self.note(), self.server.time)
            body = dict(self.note(), kind="correction", corrects="nowhere", issue=None)
            db.execute(
                "INSERT INTO journal VALUES ('forged','correction','person',NULL,?)", (json.dumps(body),)
            )
            with patch.object(sqlite_chain, "_file"):
                sqlite_chain.add_entry(db, self.portal.id, "forged")
        with self.assertRaisesRegex(Error, "changed at entry"):
            self.check()

    def note(self):
        return journal.checked(
            dict(
                kind="team.note",
                sentence="Made up",
                actor=dict(type="person"),
                source="person",
                basis="stated",
            )
        )
