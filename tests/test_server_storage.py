"""The journal's storage and proof: what a hash covers, what is current, and who an entry names."""

import json
import sqlite3
import unittest
import uuid
from contextlib import closing
from unittest.mock import patch

from dailies.tracker import Error

try:
    from dailies.server import (
        sqlite_chain,
        sqlite_journal,
        sqlite_people,
        sqlite_rows,
        sqlite_state,
        stamps,
    )
    from tests.test_server_promises import Promising
    from tests.test_server_steps import STEPS
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None


class Storage(Promising):
    def setUp(self):
        super().setUp()
        self.ask("set_steps", self.max, steps=STEPS)

    def person(self, caller):
        return self.access.describe(caller)[0].id

    def entries(self, kind, **narrow):
        rows = self.ask("journal", limit=200, **narrow)["entries"]
        return [row for row in rows if row.get("kind") == kind]

    def correct(self, entry, **changes):
        given = dict(
            kind="correction",
            sentence="Put right",
            actor=dict(type="person", name="max@example.com"),
            source="person",
            basis="stated",
            corrects=entry,
            data=dict(set=changes),
        )
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            added = sqlite_journal.add(
                db, self.portal.id, given, self.server.time, person=self.access.person_id
            )
        return added["entry"]

    def move(self, to, issue="A-1"):
        on = self.ask("steps", issue=issue)["issue"]["step"]
        more = {"from": on["id"]} if on else {}
        return self.ask("move_issue", self.key, issue=issue, to=to, **more)["entry"]

    def on(self, issue="A-1"):
        found = self.ask("steps", issue=issue)["issue"]["step"]
        return found and found["label"]

    def step(self, label):
        found = next(step for step in self.ask("steps")["steps"] if step["label"] == label)
        return dict(id=found["id"], label=label)


class Proof(Storage):
    def test_a_changed_rule_alone_leaves_the_history_checking(self):
        self.move("Build")
        mark = self.check()

        def other_rule(db, number, body, schema):
            db.execute(
                f"INSERT OR REPLACE INTO {schema}issue_step VALUES (?,'x','Other',NULL,?)",
                (body["issue"]["key"], number),
            )

        with patch.dict(sqlite_state.KINDS, {"step.moved": other_rule}):
            self.assertEqual(self.check(), mark)
            self.assertEqual(len(self.repairs()), 1)
        newer = sqlite_state.RULES + 1
        with patch.object(sqlite_state, "RULES", newer):
            self.assertEqual(self.check(), mark)  # Made again by the new version, and that is no repair.
        self.assertEqual(len(self.repairs()), 1)
        self.assertEqual(self.sql("SELECT version FROM rules"), [(newer,)])

    def test_a_changed_table_never_marks_a_backup_incomplete(self):
        self.move("Build")
        self.sql("UPDATE issue_step SET label='Released'")
        made = self.backups.make()
        self.assertEqual((made.incomplete, made.changed), (False, ()))

    def test_an_empty_field_is_the_same_as_none(self):
        self.move("Build")
        mark = self.check()
        number, body = self.sql("SELECT number,body FROM journal WHERE kind='step.moved'")[0]
        padded = dict(json.loads(body), branch=None, result="", evidence={}, corrects=None)
        self.sql("UPDATE journal SET body=? WHERE number=?", json.dumps(padded, indent=1), number)
        seq, raw = self.sql("SELECT seq,event FROM events ORDER BY seq LIMIT 1")[0]
        self.sql("UPDATE events SET event=? WHERE seq=?", json.dumps(dict(json.loads(raw), note="")), seq)
        self.assertEqual(self.check(), mark)

    def test_emptying_a_field_in_a_correction_is_not_the_same_as_leaving_it_out(self):
        emptied = dict(data=dict(set=dict(finished=None)))
        self.assertEqual(sqlite_rows.meaning(emptied), emptied)
        self.assertEqual(sqlite_rows.meaning(dict(data=dict(set={}, x=""))), dict(data=dict(set={})))
        self.assertEqual(
            sqlite_rows.meaning(dict(a=0, b=False, c=[None, ""])), dict(a=0, b=False, c=[None, ""])
        )

    def test_the_hashes_of_these_examples_never_change(self):
        """If this fails, the stored meaning changed: raise sqlite_rows.FORMAT and say why."""
        event = dict(at=1, actor="sam", kind="note", detail="Made up", extra="")
        context = dict(actor=dict(type="agent", name="bot", key_id="k1"), **{"for": dict(id="p1")})
        entry = sqlite_rows.load(
            "e1",
            "team.note",
            "person",
            None,
            json.dumps(context),
            json.dumps(dict(sentence="Made up", basis="stated", received="2027-01-01T00:00:00Z")),
        )
        sender = sqlite_rows.context_hash(context)
        key, before = bytes(range(16)), "0" * 96
        history = sqlite_chain._history("A-1", event)
        found = [
            sender,
            sqlite_chain._digest(before, "project", 1, 7, 0, key, history),
            sqlite_chain._digest(before, "project", 2, "e1", 0, key, sqlite_chain._entry(entry, sender)),
        ]
        self.assertEqual([value[:32] for value in found], GOLDEN)

    def test_an_entry_stores_nothing_empty_and_reads_back_with_every_field(self):
        self.move("Build")
        body = self.sql("SELECT body FROM journal WHERE kind='step.moved'")[0][0]
        stored = json.loads(body)
        self.assertEqual({name for name, value in stored.items() if value in (None, "", {}, [])}, set())
        self.assertFalse({"entry", "actor", "for", "kind", "source", "source_id"} & set(stored))
        self.assertNotIn('": ', body)
        (row,) = self.entries("step.moved")
        for name in ("result", "task", "worktree", "branch", "corrects", "run", "evidence"):
            self.assertIsNone(row[name], name)
        self.assertEqual((row["kind_version"], row["actor"]["name"]), (1, "bot"))

    def test_the_same_sender_is_saved_once(self):
        self.move("Build")
        self.move("Released")
        self.assertEqual(self.sql("SELECT count(*) FROM contexts WHERE body LIKE '%bot%'"), [(1,)])

    def test_new_entry_ids_sort_by_time(self):
        ids = [stamps.new_id(1000 + step) for step in range(3)]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual({uuid.UUID(each).version for each in ids}, {7})
        self.assertEqual({uuid.UUID(each).variant for each in ids}, {uuid.RFC_4122})
        self.move("Build")
        self.move("Released")
        first, second = (row["entry"] for row in self.entries("step.moved"))
        self.assertLess(first, second)

    def test_a_missing_table_reads_as_nothing_until_it_is_made_again(self):
        self.move("Build")
        self.sql("DROP TABLE issue_step")
        self.assertIsNone(self.on())
        self.check()
        self.assertEqual(self.on(), "Build")
        self.sql("DROP TABLE journal")
        self.assertEqual(self.ask("steps")["version"], 0)
        with closing(sqlite3.connect(self.file)) as db:
            self.assertIsNone(sqlite_rows.find(db, "j.entry=?", "x"))

    def test_a_preview_file_is_refused(self):
        self.sql("CREATE TABLE chain(number INTEGER)")
        for read in (lambda: self.ask("journal"), self.check, lambda: self.move("Build")):
            with self.assertRaisesRegex(Error, "unreleased preview"):
                read()


class Corrected(Storage):
    def test_a_corrected_step_move_moves_the_issue(self):
        self.move("Build")
        moved = self.move("Released")
        self.correct(moved, data=dict(to=self.step("In review")))
        self.assertEqual(self.on(), "In review")
        again = self.correct(moved, data=dict(to=self.step("Planned")))
        self.assertEqual(self.on(), "Planned")
        self.correct(again, data=dict(set=dict(data=dict(to=self.step("Build")))))  # Of a correction.
        self.assertEqual(self.on(), "Build")
        self.check()
        self.assertEqual(self.repairs(), [])

    def test_a_move_corrected_to_another_issue_leaves_the_first(self):
        self.move("Build")
        moved = self.move("Released")
        self.correct(moved, issue=dict(key="B-2", id="x"))
        self.assertEqual((self.on(), self.on("B-2")), ("Build", "Released"))
        self.check()
        self.assertEqual(self.repairs(), [])

    def test_a_correction_that_makes_no_sense_leaves_what_is_current(self):
        moved = self.move("Build")
        self.correct(moved, data=dict(to="Released"), issue=dict(id="x"), started=7)
        self.assertEqual(self.on(), "Build")
        self.check()

    def test_a_corrected_result_is_the_one_that_counts(self):
        uid = self.promise(self.pat)
        older = self.ask("ci_result", source_id="1", result="failed", name="tests", issue="A-1")
        self.server.time += 60
        self.ask("ci_result", source_id="2", result="passed", name="tests", issue="A-1")
        # The older run really finished last.
        self.correct(older["entry"], finished="2030-01-01T00:00:00Z", data=dict(name="tests"))
        (found,) = self.ask("show_promise", promise=uid)["issues"][0]["results"]
        self.assertEqual(found["result"], "failed")
        self.correct(older["entry"], data=dict(name="lint"))
        names = [row["name"] for row in self.ask("show_promise", promise=uid)["issues"][0]["results"]]
        self.assertEqual(sorted(names), ["lint", "tests"])
        self.check()
        self.assertEqual(self.repairs(), [])

    def test_a_corrected_test_task_result_moves_with_it(self):
        uid = self.promise(self.pat)
        self.ask("change_task", issue="A-1", task="1", action="start")
        self.ask("change_task", issue="A-1", task="1", action="done")
        done = self.entries("task.done", issue="A-1")[0]
        self.correct(done["entry"], sentence="Reworded")
        self.check()
        self.assertEqual(self.repairs(), [])
        self.assertEqual(self.ask("show_promise", promise=uid)["issues"][0]["results"], [])

    def test_a_corrected_promise_reads_as_corrected(self):
        uid = self.promise(self.pat, date="2027-03-01")
        (made,) = self.entries("promise.made")
        self.correct(made["entry"], data=dict(what="Ship the other page", date="2027-04-01", by="x"))
        found = self.ask("promises")["promises"][0]
        self.assertEqual(
            (found["what"], found["date"], found["by"]),
            ("Ship the other page", "2027-04-01", "pat@example.com"),
        )
        self.correct(made["entry"], data=dict(to="max@example.com", meeting="Review"))
        found = self.ask("show_promise", promise=uid)["promise"]
        self.assertEqual((found["to"], found["meeting"]), ("Max", "Review"))
        self.check()
        self.assertEqual(self.repairs(), [])


class Names(Storage):
    def test_entries_hold_a_persons_id_and_reads_give_the_address(self):
        self.promise(self.pat, to="max@example.com", what="Tell dana@example.com and zed@outside.test")
        self.move("Build")
        stored = str(self.sql("SELECT body FROM journal")) + str(self.sql("SELECT body FROM contexts"))
        stored += str(self.sql("SELECT by_email,to_name,what,proposer FROM promise"))
        self.assertNotIn("example.com", stored)
        self.assertIn("zed@outside.test", stored)  # Nobody here, so there is no ID to keep.
        (made,) = self.entries("promise.made")
        self.assertEqual(
            made["sentence"],
            "pat@example.com promised max@example.com: Tell dana@example.com and zed@outside.test",
        )
        self.assertEqual((made["actor"]["name"], made["for"]["email"]), ("pat@example.com",) * 2)
        for who in (self.pat, self.max):
            self.assertEqual(
                len(self.ask("promises", who, mine="to me" if who is self.max else "by me")["promises"]), 1
            )

    def test_a_removed_person_is_said_to_be_removed(self):
        self.promise(self.pat)
        self.access.remove_person(self.olive, "pat@example.com")
        self.assertEqual(self.ask("promises")["promises"][0]["by"], "pat@example.com (removed)")
        gone = sqlite_people.decode(sqlite_people.mark("0" * 36), self.work._address)
        self.assertEqual(gone, "somebody no longer on this server")

    def test_nobody_can_type_the_marks(self):
        forged = sqlite_people.mark(self.person(self.olive))
        with self.assertRaisesRegex(Error, "control characters"):
            self.promise(self.pat, what=f"See {forged}")
        with self.assertRaisesRegex(Error, "control characters"):
            self.work.send(self.olive, "Portal", "add_tasks", dict(issue="A-1", tasks=[forged]), "x")

    def test_a_shortened_sentence_never_keeps_half_a_mark(self):
        self.promise(self.pat, what="x" * 120 + " olive@example.com" * 8)
        (made,) = self.entries("promise.made")
        self.assertNotIn("\x01", made["sentence"])

    def test_a_signed_in_proposer_sees_what_they_wrote_and_a_key_does_not(self):
        uid = self.promise(self.dana, by="pat@example.com")
        found = self.ask("promises", self.dana)["promises"]
        self.assertEqual([(row["promise"], row["confirmed"]) for row in found], [(uid, False)])
        self.assertEqual(self.ask("show_promise", self.dana, promise=uid)["promise"]["confirmed"], False)
        self.assertEqual(self.entries("promise.proposed")[0]["data"]["by"], "pat@example.com")
        self.assertEqual(self.ask("promises", self.key)["promises"], [])
        with self.assertRaisesRegex(Error, "or a manager"):
            self.ask("confirm_promise", self.dana, promise=uid)
        self.assertEqual(self.ask("promises", self.dana)["promises"][0]["confirmed"], False)

    def test_what_a_key_wrote_for_its_person_stays_hidden_from_them(self):
        self.promise(self.key, by="pat@example.com")
        self.assertEqual(self.ask("promises", self.dana)["promises"], [])


GOLDEN = [
    "ea8fa2299e1226f649a33f1c75e55b4d",
    "72fa9ddddc39652c7bf5d77858889bfc",
    "54b26808197db3dd1cc059733041e712",
]


class ReviewFixes(Storage):
    def test_a_result_of_unknown_time_has_none_and_replaces_nothing_known(self):
        self.ask("ci_result", source_id="new", result="passed", issue="A-1")
        self.ask("ci_result", source_id="old", result="failed", issue="A-1", age="unknown")
        self.assertEqual(self.sql("SELECT count(*) FROM issue_latest WHERE at<>''"), [(1,)])
        self.ask("add_tasks", issue="A-1", tasks=["Check it"], test=True)
        self.ask("change_task", self.key, age="unknown", issue="A-1", task="2", action="pass")
        uid = self.ask("promise", self.max, what="x", by="dana@example.com", to="max", issues=["A-1"])
        found = self.ask("show_promise", promise=uid["promise"])["issues"][0]["results"]
        self.assertEqual(
            sorted((row["result"], row["finished"] is None) for row in found),
            [("passed", False), ("passed", True)],
        )

    def test_a_move_put_on_another_issue_takes_its_time_with_it(self):
        self.ask("create_issue", key="B-2", title="Other", tasks=["One"])
        self.correct(self.move("Build"), issue=dict(key="B-2", id="b"))
        self.assertEqual((self.on("A-1"), self.on("B-2")), (None, "Build"))
        for key, count in (("A-1", 0), ("B-2", 1)):
            with self.subTest(key):
                self.assertEqual(len(self.ask("times", issue=key)["visits"]), count)


if __name__ == "__main__":
    unittest.main()
