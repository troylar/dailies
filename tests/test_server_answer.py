"""What show_promise gives a page: steps, doubt, finished work, names and where each part came from."""

import json
import unittest
from dataclasses import replace
from unittest.mock import patch

from dailies.tracker import Error

try:
    from dailies.server.sqlite_projects import Projects
    from tests.test_server_from import FROM, Origins
    from tests.test_server_steps import STEPS
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None


class Answer(Origins):
    def setUp(self):
        super().setUp()
        self.ask("set_steps", self.max, steps=STEPS)
        self.said("move_issue", FROM, self.key, issue="A-1", to="Build")
        self.uid = self.ask(
            "promise", self.olive, what="The import fix", to="dana@example.com", issues=["A-1"]
        )["promise"]

    def shown(self, caller=None):
        return self.ask("show_promise", caller or self.olive, promise=self.uid)

    def outside(self, operation="show_promise", **arguments):
        """Read as the view-only person will: the person it was promised to, and nothing else."""
        real = Projects._viewer

        def viewer(work, caller, entry):
            return replace(real(work, caller, entry), outside=True)

        with patch.object(Projects, "_viewer", viewer):
            return self.ask(operation, self.dana, **(arguments or dict(promise=self.uid)))

    def finish(self):
        self.said("change_task", FROM, self.key, issue="A-1", task="1", action="start")
        self.server.time += 60
        self.said("change_task", FROM, self.key, issue="A-1", task="1", action="done")

    def test_the_steps_so_far_and_those_to_come(self):
        self.server.time += 100
        self.ask("move_issue", self.key, issue="A-1", to="In review", **{"from": "Build"})
        (issue,) = self.shown()["issues"]
        self.assertEqual(
            [(step["label"], step["meaning"]) for step in issue["steps"]],
            [("Build", "active"), ("In review", "waiting")],
        )
        self.assertLess(issue["steps"][0]["at"], issue["steps"][1]["at"])
        self.assertEqual(issue["steps_to_come"], [dict(label="Released", meaning="done")])

    def test_finished_tasks_on_a_step_that_means_active_are_doubted(self):
        (issue,) = self.shown()["issues"]
        self.assertEqual((issue["step_doubt"], issue["finished"]), (None, None))
        self.finish()
        (issue,) = self.shown()["issues"]
        self.assertEqual(issue["step_doubt"]["tasks"], 1)
        self.assertEqual(issue["step_doubt"]["at"], issue["finished"]["at"])
        self.assertEqual(issue["finished"]["by"]["type"], "agent")
        self.assertEqual(issue["finished"]["by"]["name"], "Dana")
        self.assertEqual(issue["finished"]["tasks"], 1)
        # A step that waits or is done is not doubted, and reading changed nothing.
        self.ask("move_issue", self.key, issue="A-1", to="In review", **{"from": "Build"})
        (issue,) = self.shown()["issues"]
        self.assertIsNone(issue["step_doubt"])
        self.assertIsNotNone(issue["finished"])

    def test_a_team_member_gets_names_and_where_each_part_came_from(self):
        self.finish()
        self.said("ci_result", FROM, self.key, source_id="1", result="passed", issue="A-1")
        self.said("run_start", FROM, self.key, run="r1", name="unit tests", issue="A-1")
        found = self.shown()
        self.assertEqual((found["promise"]["by"], found["promise"]["to"]), ("Olive", "Dana"))
        (issue,) = found["issues"]
        parts = [issue, issue["results"][0], issue["running"][0], issue["finished"]]
        for part in parts:
            self.assertEqual(
                part["from"],
                dict(
                    tool="claude",
                    repo="example/portal",
                    worktree="portal-import",
                    branch="fix/import#2",
                    commit="4f2a9c1",
                    session="s-8f2",
                    link="https://github.com/example/portal/pull/7",
                ),
            )
        self.assertEqual(issue["running"][0]["who"]["for"], dict(name="Dana"))
        self.assertNotIn("\x01", json.dumps(found))

    def test_a_part_that_was_not_recorded_is_left_out(self):
        self.said("ci_result", dict(tool="codex"), self.key, source_id="1", result="passed", issue="A-1")
        self.assertEqual(self.shown()["issues"][0]["results"][0]["from"], dict(tool="codex"))
        self.said("ci_result", None, self.key, source_id="2", result="passed", name="lint", issue="A-1")
        self.assertIsNone(self.shown()["issues"][0]["results"][0]["from"])

    def test_the_person_it_was_promised_to_gets_names_and_no_address_or_source(self):
        self.finish()
        self.said("ci_result", FROM, self.key, source_id="1", result="passed", issue="A-1")
        self.said("run_start", FROM, self.key, run="r1", name="mail max@example.com", issue="A-1")
        self.ask("add_tasks", issue="A-1", tasks=["Tell dana@example.com and zoe@example.net"])
        found = self.outside()
        text = json.dumps(found)
        for private in (
            "@",
            "portal-import",
            "fix/import",
            "4f2a9c1",
            "s-8f2",
            "claude",
            "github",
            '"from"',
            '"entry"',
            '"step_entry"',
            '"key_id"',
            "\x01",
        ):
            with self.subTest(private):
                self.assertNotIn(private, text.replace("\\u0001", "\x01"))
        (issue,) = found["issues"]
        self.assertEqual((found["promise"]["by"], found["promise"]["to"]), ("Olive", "Dana"))
        self.assertEqual(issue["tasks_left"][0]["name"], "Tell Dana and somebody")

    def test_their_list_holds_names_and_only_what_is_theirs(self):
        self.ask("promise", self.olive, what="x", to="a client", issues=["A-1"])
        self.ask("promise", self.olive, what="Ask max@example.com", to="dana@example.com", issues=["A-1"])
        found = self.outside("promises", mine="to me")["promises"]
        self.assertEqual([(row["by"], row["to"]) for row in found], [("Olive", "Dana")] * 2)
        self.assertEqual(found[1]["what"], "Ask Max")
        self.assertEqual(len(self.outside("promises", issue="A-1")["promises"]), 2)
        self.assertNotIn("@", json.dumps(self.outside("promises", mine="by me")))

    def test_only_a_confirmed_promise_made_to_them_can_be_read_that_way(self):
        other = self.ask("promise", self.olive, what="x", to="a client", issues=["A-1"])["promise"]
        unsure = self.ask("promise", self.key, what="y", to="dana@example.com", issues=["A-1"])["promise"]
        for uid in (other, unsure):
            self.uid = uid
            with self.subTest(uid), self.assertRaisesRegex(Error, "no promise with that ID"):
                self.outside()


if __name__ == "__main__":
    unittest.main()
