"""One journal for everything that happens in a server project."""

import io
import json
import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path

from dailies.storage import Store
from dailies.tracker import Error

try:
    from dailies.server import cli, journal, sqlite_journal
    from tests import test_server_chain as chain
    from tests.server_kit import OWNER
    from tests.test_server_backups import Home
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

# Ten made-up entries. Every later version must read them.
TEN = json.loads((Path(__file__).parent / "fixtures" / "journal_entries.json").read_text())
NOW = 1_800_000_000.0


class Journal(Home):
    # Borrow the helpers only, so the chain's own tests run once, in their own file.
    change = chain.Chain.change
    sql = chain.Chain.sql
    check = chain.Chain.check
    history = chain.Chain.history

    def setUp(self):
        super().setUp()
        self.portal = next(p for p in self.access.projects(self.olive) if p.name == "Portal")
        self.file = self.settings.folder / "projects" / f"{self.portal.id}.db"

    def add(self, entry, now=NOW):
        with closing(sqlite3.connect(self.file)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            return sqlite_journal.add(db, self.portal.id, entry, now)

    def page(self, **more):
        return self.work.journal(self.olive, "Portal", **more)

    def written(self):
        """Add the ten, pointing the answer and the correction at entries that exist."""
        added = []
        for entry in TEN:
            if entry["kind"] == "answer":
                entry = dict(entry, data=dict(question=added[5]["entry"]))
            if entry["kind"] == "correction":
                entry = dict(entry, corrects=added[3]["entry"])
            added.append(self.add(entry))
        return added

    def test_the_ten_entries_read_back_as_written(self):
        added = self.written()
        found = [row for row in self.page()["entries"] if row["entry"] in {e["entry"] for e in added}]
        later = {entry["corrects"]: [entry["entry"]] for entry in added if entry["corrects"]}
        with closing(sqlite3.connect(self.file)) as db:
            expected = [
                dict(
                    number=3 + index,
                    **sqlite_journal.told(db, entry),
                    corrected_by=later.get(entry["entry"], []),
                )
                for index, entry in enumerate(added)
            ]
        self.assertEqual(found, expected)
        for sent, kept in zip(TEN, added, strict=True):
            for name in ("kind", "kind_version", "sentence", "result", "actor", "for", "basis", "run"):
                self.assertEqual(kept[name], sent[name], name)
        self.assertEqual(self.check()[0].partition(":")[0], "12")

    def test_task_changes_read_as_entries_too(self):
        self.history()
        entries = self.page()["entries"]
        kinds = [row["kind"] for row in entries]
        self.assertEqual(kinds, ["issue.created", "task.added", "task.started", "question", "task.done"])
        created, _, started, question, done = entries
        self.assertEqual(started["sentence"], f"{OWNER} started “One”")
        self.assertEqual(question["sentence"], f"{OWNER} asks {OWNER}: Ship it?")
        self.assertEqual(question["data"]["to"], question["for"]["id"])
        self.assertEqual((started["started"], started["finished"]), (started["received"], None))
        self.assertEqual((done["result"], done["finished"]), ("done", done["received"]))
        self.assertEqual((started["basis"], started["source"], started["task"]), ("stated", "person", 1))
        self.assertEqual(created["issue"]["key"], "A-1")
        self.assertEqual({row["issue"]["id"] for row in entries}, {created["issue"]["id"]})
        fields = set(journal.FIELDS) - {"sent_from"} | {"from", "happened", "happened_unknown", "seconds"}
        self.assertTrue(all(fields < set(row) for row in entries))

    def test_an_answer_names_its_question(self):
        self.change("wait", text="Which?", waiting_on=OWNER)
        asked = self.work.page(self.olive, "Portal", {})[2]["pictures"]["needs_you"][0]["at"]
        self.work.answer(self.olive, "Portal", "A-1", 1, asked, "Blue")
        question, answer = self.page()["entries"][-2:]
        self.assertEqual((answer["kind"], answer["sentence"]), ("answer", f"{OWNER}: Blue"))
        self.assertEqual(answer["data"]["question"], question["entry"])

    def test_every_kind_of_change_has_a_plain_sentence(self):
        self.work.call(self.olive, "Portal", "add_tasks", dict(issue="A-1", tasks=["Check"], test=True))
        self.change("wait", text="A build")
        self.change("start")
        self.change("pause")
        self.change("drop", text="Not needed")
        self.change("fail", task="2", text="Broke")
        self.work.note(self.olive, "Portal", "A-1", "x" * 400, "long")
        self.change("pass", task="2")
        entries = self.page()["entries"]
        kinds = [(row["kind"], row["result"]) for row in entries[3:]]
        self.assertEqual(
            kinds,
            [
                ("task.waiting", None),
                ("task.started", None),
                ("task.paused", None),
                ("task.dropped", "cancelled"),
                ("test.finished", "failed"),
                ("note", None),
                ("test.finished", "passed"),
            ],
        )
        self.assertTrue(all(0 < len(row["sentence"]) <= 200 for row in entries))

    def test_a_reopened_task_is_not_called_paused(self):
        self.change("done")
        self.change("reopen")
        found = self.page()["entries"][-1]
        self.assertEqual((found["kind"], found["sentence"]), ("task.reopened", f"{OWNER} reopened “One”"))

    def test_a_reported_commit_says_it_was_measured_by_a_hook(self):
        commit = "a1c9f02" + "0" * 33
        report = dict(repository="github.com/example/portal", commit=commit, keys="A-1", recent=True)
        report["happened_at"] = "2027-01-01T08:00:00Z"
        self.work.send(self.olive, "Portal", "record_commit", report, "commit-1")
        found = self.page()["entries"][-1]
        self.assertEqual(
            (found["kind"], found["source"], found["source_id"], found["basis"]),
            ("commit", "hook", commit, "measured"),
        )

    def test_a_failure_that_is_not_a_test_result(self):
        self.change()
        store = Store(self.file, read_only=True, existing=True)
        with closing(store.db):
            feature = store.read("A-1")
        event = dict(at=NOW, actor="a", kind="fail", state="failed", id=1, detail="Broke")
        found = journal.from_event(feature, event, dict(key="A-1", id="x"), [])
        self.assertEqual((found["kind"], found["result"]), ("task.failed", "failed"))
        old = dict(at=NOW, actor="a", kind="record", payload=dict(kind="commit", data=dict(commit="abc")))
        found = journal.from_event(feature, old, dict(key="A-1", id="x"), [])
        self.assertEqual((found["source"], found["source_id"], found["basis"]), (None, None, None))

    def test_history_from_before_entry_ids_keeps_its_unknowns(self):
        self.sql("DROP TABLE journal")
        seq, raw = self.sql("SELECT seq,event FROM events ORDER BY seq LIMIT 1")[0]
        old = {k: v for k, v in json.loads(raw).items() if k not in ("entry", "user_id", "key_id")}
        self.sql("UPDATE events SET event=? WHERE seq=?", json.dumps(old), seq)
        self.assertEqual(self.page(), dict(entries=[], next=None))
        self.change()
        first = self.page()["entries"][0]
        unknown = (
            first["entry"],
            first["source"],
            first["basis"],
            first["actor"]["type"],
            first["for"]["id"],
        )
        self.assertEqual(unknown, (None,) * 5)

    def test_the_same_result_sent_twice_adds_one_entry(self):
        first = self.add(TEN[3])
        self.assertEqual(self.add(TEN[3], NOW + 60), first)
        self.assertEqual([row["kind"] for row in self.page()["entries"]].count("ci.finished"), 1)
        with self.assertRaisesRegex(Error, "recorded differently"):
            self.add(dict(TEN[3], result="passed"))
        self.add(dict(TEN[3], source_id="3318:2"))
        self.check()

    def test_a_correction_cannot_change_who_or_point_nowhere(self):
        target = self.add(TEN[3])["entry"]
        correction = dict(TEN[8], corrects=target)
        for name in ("actor", "for", "received", "basis", "kind"):
            with self.subTest(name), self.assertRaisesRegex(Error, "may change only"):
                self.add(dict(correction, data=dict(set={name: "x"})))
        with self.assertRaisesRegex(Error, "no entry with that ID"):
            self.add(dict(correction, corrects="nothing"))
        self.add(correction)
        event = json.loads(self.sql("SELECT event FROM events ORDER BY seq LIMIT 1")[0][0])
        self.add(dict(correction, corrects=event["entry"]))

    def test_an_entry_is_checked_before_it_is_written(self):
        wrong = {
            "Unknown field": dict(extra=1),
            "Unknown kind": dict(kind="deploy"),
            "Unknown kind version": dict(kind_version=0),
            "one sentence": dict(sentence=None),
            "up to 200": dict(sentence="x" * 201),
            "one line": dict(branch="a\nb"),
            "Unknown result": dict(result="fine"),
            "how this is known": dict(basis=None),
            "who or what": dict(actor=dict(type="robot")),
            "where this came from": dict(source=None),
            "task as a number": dict(task="3"),
            "ISO time": dict(started="yesterday"),
            "time zone": dict(started="2027-01-01T08:00:00"),
            "data as an object": dict(data=[1]),
            "within 4096 bytes": dict(data=dict(text="x" * 5000)),
            "names the entry it corrects": dict(corrects="abc"),
            "Blocked journal entry": dict(data=dict(text="password: made-up-value")),
        }
        before = self.check()
        for said, change in wrong.items():
            with self.subTest(said), self.assertRaisesRegex(Error, said):
                self.add(dict(TEN[1], **change))
        with self.assertRaisesRegex(Error, "Unknown result"):
            self.add(dict(TEN[8], corrects="x", data=dict(set=dict(result="fine"))))
        self.assertEqual(self.check(), before)

    def test_a_changed_or_slipped_in_entry_is_caught(self):
        self.add(TEN[3])
        saved = self.sql("SELECT body,source_id FROM journal WHERE seq IS NULL")[0]
        for statement, value in (
            ("body=?", saved[0].replace('"failed"', '"passed"')),
            ("source_id=?", "1:1"),
            ("body=?", "not json"),
            ("kind=?", "commit"),
            ("context=?", 99),
        ):
            with self.subTest(statement, value=value):
                self.sql(f"UPDATE journal SET {statement} WHERE seq IS NULL", value)
                with self.assertRaisesRegex(Error, "changed at entry 3"):
                    self.check()
                restore = "UPDATE journal SET body=?,source_id=?,kind='ci.finished',context=1"
                self.sql(f"{restore} WHERE seq IS NULL", *saved)
                self.check()
        sender = self.sql("SELECT body FROM contexts")[0][0]
        self.sql("UPDATE contexts SET body=?", sender.replace('"ci"', '"agent"'))
        with self.assertRaisesRegex(Error, "changed at entry 3"):
            self.check()
        self.sql("UPDATE contexts SET body=?", sender)
        self.sql("INSERT INTO journal(number,late,hash,key,entry) VALUES (9,0,'x',x'00','z')")
        with self.assertRaisesRegex(Error, "changed at entry 4"):
            self.check()

    def test_pages_follow_the_number(self):
        self.history()
        first = self.page(limit=2)
        self.assertEqual(([row["number"] for row in first["entries"]], first["next"]), ([1, 2], 2))
        rest = self.page(after=first["next"])
        self.assertEqual(([row["number"] for row in rest["entries"]], rest["next"]), ([3, 4, 5], None))
        for more in (dict(limit=0), dict(limit=201), dict(after=-1)):
            with self.subTest(more), self.assertRaises(Error):
                self.page(**more)

    def test_the_command_prints_the_journal(self):
        self.history()
        said = io.StringIO()
        with redirect_stdout(said):
            cli.main(["--data", str(self.settings.folder), "project", "journal", "Portal", "--limit", "2"])
        self.assertIn("issue.created", said.getvalue())
        self.assertIn("More: --after 2", said.getvalue())
        with redirect_stdout(io.StringIO()) as whole:
            cli.main(["--data", str(self.settings.folder), "project", "journal", "Portal"])
        self.assertNotIn("More:", whole.getvalue())


if __name__ == "__main__":
    unittest.main()
