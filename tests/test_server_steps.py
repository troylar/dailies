"""A project's steps, and which one each issue is on."""

import json
import sqlite3
import unittest
from contextlib import closing

from dailies.tracker import Error

try:
    from dailies.server import operations
    from dailies.server.access import Refused
    from dailies.server.roles import Role
    from tests.test_server_backups import Home
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

STEPS = [
    dict(label="Planned", meaning="not started"),
    dict(label="Build", meaning="active"),
    dict(label="In review", meaning="waiting"),
    dict(label="Released", meaning="done"),
]


class Team(Home):
    """Olive owns the server, Dana is a member and Max a manager of Portal."""

    def setUp(self):
        super().setUp()
        self.portal = next(p for p in self.access.projects(self.olive) if p.name == "Portal")
        self.file = self.settings.folder / "projects" / f"{self.portal.id}.db"
        self.access.set_role(self.olive, "max@example.com", "Portal", Role.MANAGER, "Max")
        self.max = self.access.act_as("max@example.com")
        self.dana = self.access.act_as("dana@example.com")
        self.key = self.access.use_key(self.access.add_key(self.dana, "bot", ["Portal"])[1])
        self.used = 0

    def ask(self, operation, caller=None, /, age=None, uid=None, **arguments):
        self.used += 1
        self.server.time += 1
        sent = operations.Sent(uid or f"{operation}-{self.used}")
        if age is not None:
            sent = operations.Sent(sent.uid, age)
        return self.work.operate(caller or self.olive, "Portal", operation, arguments, sent)

    def sql(self, statement, *values):
        with closing(sqlite3.connect(self.file)) as db, db:
            return db.execute(statement, values).fetchall()

    def check(self):
        return self.work.check_history(self.olive, "Portal")

    def repairs(self):
        return [e for e in self.access.log(self.olive, 100)[0] if e.action == "history.repair"]

    def assert_repaired(self, statement, *tables):
        """The history still checks, the tables are as they were, and the log says they were rebuilt."""
        before = [self.sql(f"SELECT * FROM {name} ORDER BY 1,2") for name in tables]
        logged = len(self.repairs())
        mark = self.check()
        self.sql(statement)
        self.assertEqual(self.check(), mark)
        self.assertEqual([self.sql(f"SELECT * FROM {name} ORDER BY 1,2") for name in tables], before)
        return len(self.repairs()) - logged


class Steps(Team):
    def setUp(self):
        super().setUp()
        self.made = self.ask("set_steps", self.max, steps=STEPS)

    def on(self, issue="A-1"):
        found = self.ask("steps", issue=issue)["issue"]
        return found["step"] and found["step"]["label"]

    def move(self, to, caller=None, **more):
        return self.ask("move_issue", caller or self.key, issue="A-1", to=to, **more)

    def test_a_manager_sets_the_steps_and_everyone_on_the_project_reads_them(self):
        found = self.ask("steps", self.key)
        self.assertEqual(found["version"], 1)
        self.assertEqual([step["label"] for step in found["steps"]], [step["label"] for step in STEPS])
        self.assertEqual(len({step["id"] for step in found["steps"]}), 4)
        self.assertNotIn("issue", found)
        self.assertEqual(self.ask("set_steps", self.max, steps=STEPS)["version"], 1)  # Nothing changed.

    def test_only_a_person_who_manages_sets_them(self):
        manager_key = self.access.use_key(self.access.add_key(self.max, "boss", ["Portal"])[1])
        with self.assertRaisesRegex(Error, "Only a person"):
            self.ask("set_steps", manager_key, steps=STEPS)
        with self.assertRaises(Refused):
            self.ask("set_steps", self.dana, steps=STEPS)

    def test_steps_that_do_not_make_sense_are_refused(self):
        one = dict(label="One", meaning="active")
        for needle, steps in (
            ("2 to 12", [one]),
            ("2 to 12", [dict(one, label=str(n)) for n in range(13)]),
            ("different", [one, dict(one)]),
            ("meaning", [one, dict(label="Two", meaning="nearly")]),
            ("label", [one, dict(label="x" * 61, meaning="done")]),
            ("label", [one, dict(meaning="done")]),
            ("Unknown", [one, dict(label="Two", meaning="done", id="s-nothing")]),
            ("only", [one, dict(label="Two", meaning="done", color="red")]),
        ):
            with self.subTest(needle=needle), self.assertRaisesRegex(Error, needle):
                self.ask("set_steps", self.max, steps=steps)
        with self.assertRaisesRegex(Error, "credential"):
            self.ask("set_steps", self.max, steps=[one, dict(label="password=hunter2x9", meaning="done")])
        self.assertEqual(self.ask("steps")["version"], 1)

    def test_a_key_moves_an_issue_by_naming_both_steps(self):
        self.assertIsNone(self.on())
        moved = self.move("Build")
        self.assertEqual((moved["step"]["label"], moved["applied"]), ("Build", True))
        self.assertEqual(self.on(), "Build")
        with self.assertRaisesRegex(Error, "A-1 is on “Build”"):
            self.move("Released", **{"from": "Planned"})
        with self.assertRaisesRegex(Error, "A-1 is on “Build”"):
            self.move("Released")
        with self.assertRaisesRegex(Error, "Planned, Build, In review, Released"):
            self.move("Nowhere", **{"from": "Build"})
        identifier = self.ask("steps")["steps"][2]["id"]
        self.move(identifier, **{"from": "Build"})
        self.assertEqual(self.on(), "In review")
        self.assertEqual(self.move("In review")["result"], "already so")
        with self.assertRaisesRegex(Error, "Unknown issue"):
            self.ask("move_issue", self.key, issue="Z-9", to="Build")

    def test_work_on_an_issue_never_moves_it(self):
        self.move("Build")
        self.ask("change_task", issue="A-1", task="1", action="done")
        self.ask("ci_result", source_id="1", result="failed", issue="A-1")
        self.assertEqual(self.on(), "Build")

    def test_the_same_move_sent_twice_adds_one_entry(self):
        first = self.move("Build", uid="once")
        self.assertEqual(self.move("Build", uid="once")["entry"], first["entry"])
        with self.assertRaisesRegex(Error, "already used"):
            self.move("Released", uid="once")
        self.assertEqual(self.sql("SELECT count(*) FROM journal WHERE kind='step.moved'"), [(1,)])

    def test_a_late_move_is_kept_but_does_not_undo_a_newer_one(self):
        self.server.time += 7200
        self.move("Released")
        late = self.move("Build", age=3600)
        self.assertEqual((late["applied"], late["step"]["label"]), (False, "Released"))
        unknown = self.move("Planned", age="unknown")
        self.assertFalse(unknown["applied"])
        self.assertEqual(self.on(), "Released")
        kept = [row for row in self.ask("journal", issue="A-1")["entries"] if row["kind"] == "step.moved"]
        self.assertEqual([row["data"]["to"]["label"] for row in kept], ["Released", "Build", "Planned"])
        self.assertIsNone(kept[-1]["started"])

    def test_a_move_of_unknown_time_counts_when_nothing_known_is_there(self):
        self.assertTrue(self.move("Build", age="unknown")["applied"])
        self.assertIsNone(self.ask("steps", issue="A-1")["issue"]["since"])
        self.assertTrue(self.move("Released", **{"from": "Build"})["applied"])

    def test_a_renamed_step_keeps_its_id_and_a_removed_one_says_so(self):
        self.move("In review")
        steps = self.ask("steps")["steps"]
        renamed = [dict(steps[0]), dict(steps[1], label="Making"), dict(steps[3])]
        changed = self.ask("set_steps", self.max, steps=renamed)
        self.assertEqual((changed["version"], changed["steps"][1]["id"]), (2, steps[1]["id"]))
        found = self.ask("steps", issue="A-1")["issue"]["step"]
        self.assertEqual((found["label"], found["removed"]), ("In review", True))
        self.assertTrue(self.move("Making", **{"from": "In review"})["applied"])

    def test_a_project_without_steps_works_as_before(self):
        found = self.work.operate(self.olive, "Field", "steps", dict(issue="A-1"))
        self.assertEqual((found["version"], found["steps"], found["issue"]["step"]), (0, [], None))
        with self.assertRaisesRegex(Error, "no steps"):
            sent = operations.Sent("x")
            self.work.operate(self.olive, "Field", "move_issue", dict(issue="A-1", to="Build"), sent)

    def test_a_results_only_key_reads_and_moves_nothing(self):
        ci = self.access.use_key(self.access.add_key(self.olive, "ci", ["Portal"], results_only=True)[1])
        for operation, arguments in (("steps", {}), ("move_issue", dict(issue="A-1", to="Build"))):
            with self.subTest(operation), self.assertRaises(Refused):
                self.ask(operation, ci, **arguments)

    def test_a_move_needs_an_id(self):
        with self.assertRaisesRegex(Error, "unique id"):
            self.work.operate(self.olive, "Portal", "move_issue", dict(issue="A-1", to="Build"))

    def test_a_changed_step_table_is_repaired_and_never_called_altered_history(self):
        self.move("Build")
        for statement in (
            "UPDATE issue_step SET label='Released'",
            "INSERT INTO issue_step VALUES ('B-9','s','Build',NULL,1)",
            "DELETE FROM issue_step",
        ):
            with self.subTest(statement):
                self.assertEqual(self.assert_repaired(statement, "issue_step"), 1)
        self.assertEqual(self.assert_repaired("DROP TABLE issue_step", "issue_step"), 0)
        json.dumps(self.ask("steps", issue="A-1"))


if __name__ == "__main__":
    unittest.main()
