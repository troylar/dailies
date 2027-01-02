"""Where an update came from, what is narrowed by it, and since when things have been going on."""

import argparse
import contextlib
import io
import json
import time
import unittest
from unittest.mock import patch

from dailies.tracker import Error

try:
    from dailies.server import cli, operations, sqlite_times
    from tests.test_server_backups import Home
    from tests.test_server_steps import STEPS, Team
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

FROM = dict(
    tool="claude",
    session="s-8f2",
    repository="https://github.com/example/portal",
    worktree="portal-import",
    branch="fix/import#2",
    commit="4f2a9c1",
    links=dict(pull_request="https://github.com/example/portal/pull/7"),
)


class Origins(Team):
    def setUp(self):
        super().setUp()
        # Task events are stamped by the store's own clock, which these lengths are counted from.
        # The setup above used the real one, so a slow computer must not leave the test's clock behind it.
        self.server.time = float(int(time.time()) + 1)
        self.enterContext(patch("time.time", lambda: self.server.time))

    def said(self, operation, origin=FROM, caller=None, /, uid=None, age=None, **arguments):
        self.used += 1
        self.server.time += 1
        sent = operations.Sent(uid or f"{operation}-{self.used}", origin=origin)
        if age is not None:
            sent = operations.Sent(sent.uid, age, origin=origin)
        return self.work.operate(caller or self.key, "Portal", operation, arguments, sent)

    def rows(self, **narrow):
        return self.ask("journal", limit=200, **narrow)["entries"]


class From(Origins):
    def test_every_change_keeps_where_it_came_from(self):
        self.said("ci_result", source_id="1", result="passed", issue="A-1")
        self.said("change_task", issue="A-1", task="1", action="start")
        self.said("add_tasks", issue="A-1", tasks=["Another"])
        found = {row["kind"]: row["from"] for row in self.rows() if row["from"]}
        self.assertEqual(set(found), {"ci.finished", "task.started", "task.added"})
        for origin in found.values():
            self.assertEqual(
                (origin["tool"], origin["worktree"], origin["commit"], origin["mode"], origin["said_by"]),
                ("claude", "portal-import", "4f2a9c1", "not said", "sender"),
            )
        self.check()

    def test_links_are_built_for_github_and_marked_as_not_checked(self):
        self.said("ci_result", source_id="1", result="passed")
        links = self.rows()[-1]["from"]["links"]
        self.assertEqual(
            links,
            dict(
                pull_request="https://github.com/example/portal/pull/7",
                branch="https://github.com/example/portal/tree/fix/import%232",
                commit="https://github.com/example/portal/commit/4f2a9c1",
                compare="https://github.com/example/portal/compare/fix/import%232",
                not_checked=["branch", "commit", "compare"],
            ),
        )
        other = dict(FROM, repository="https://git.example.com/example/portal")
        self.said("ci_result", other, source_id="2", result="passed")
        self.assertEqual(
            self.rows()[-1]["from"]["links"],
            dict(pull_request="https://github.com/example/portal/pull/7"),
        )

    def test_the_same_set_is_saved_once_and_the_chain_covers_it(self):
        for number in range(3):
            self.said(
                "ci_result", dict(FROM, commit=f"4f2a9c{number}"), source_id=str(number), result="passed"
            )
        self.assertEqual(self.sql("SELECT count(*) FROM origins"), [(1,)])
        stored = self.sql("SELECT body FROM journal WHERE kind='ci.finished'")
        self.assertNotIn("portal-import", str(stored))
        self.assertNotIn("github.com/example/portal/tree", str(stored))
        mark = self.check()
        saved = self.sql("SELECT body FROM origins")[0][0]
        self.sql("UPDATE origins SET body=?", saved.replace("portal-import", "elsewhere"))
        with self.assertRaisesRegex(Error, "history was changed"):
            self.check()
        self.sql("UPDATE origins SET body=?", saved)
        self.assertEqual(self.check(), mark)
        self.sql("DELETE FROM origins")
        with self.assertRaisesRegex(Error, "history was changed"):
            self.check()

    def test_it_changes_nobody_and_the_same_id_adds_nothing(self):
        first = self.said("ci_result", uid="once", source_id="1", result="passed")
        self.said("ci_result", dict(FROM, tool="codex"), uid="once", source_id="1", result="passed")
        (row,) = [row for row in self.rows() if row["kind"] == "ci.finished"]
        self.assertEqual(row["entry"], first["entry"])
        self.assertEqual(
            (row["from"]["tool"], row["actor"]["type"], row["source"]), ("claude", "agent", "assistant")
        )
        self.assertEqual(row["for"]["email"], "dana@example.com")

    def test_without_from_nothing_is_guessed(self):
        self.ask("ci_result", source_id="1", result="passed")
        self.assertIsNone(self.rows()[-1]["from"])

    def test_what_is_refused(self):
        for needle, origin in (
            ("Unknown field in from", dict(computer="x")),
            ("object", "claude"),
            ("https", dict(repository="git@github.com:example/portal.git")),
            ("user name", dict(repository="https://me:secret@github.com/example/portal")),
            ("user name", dict(links=dict(session="https://me@example.com/s"))),
            ("https", dict(links=dict(session="http://example.com/s"))),
            ("Unknown link", dict(links=dict(dashboard="https://example.com"))),
            ("folder name", dict(worktree="/Users/sam/portal")),
            ("branch", dict(branch="/etc")),
            ("commit", dict(commit="not-a-commit")),
            ("with-person", dict(mode="maybe")),
            ("hook", dict(via="magic")),
            ("one line", dict(session="a\nb")),
            ("one line", dict(session="x" * 101)),
            ("control characters", dict(tool="\x01")),
        ):
            with self.subTest(needle=needle), self.assertRaisesRegex(Error, needle):
                self.said("ci_result", origin, source_id="9", result="passed")
        self.assertEqual([row for row in self.rows() if row["kind"] == "ci.finished"], [])

    def test_a_run_takes_its_worktree_and_branch_from_either_place_but_never_two(self):
        self.said("run_start", run="r1", name="unit tests")
        (run,) = self.ask("runs")["runs"]
        self.assertEqual(
            (run["from"]["worktree"], run["from"]["branch"]), ("portal-import", "fix/import#2")
        )
        for field in (dict(branch="other"), dict(worktree="other")):
            with self.subTest(field), self.assertRaisesRegex(Error, "differ"):
                self.said("run_start", run="r2", name="unit tests", **field)
        self.said("run_start", run="r3", name="unit tests", branch="fix/import#2", worktree="portal-import")

    def test_a_results_only_key_may_send_it_and_reads_nothing(self):
        ci = self.access.use_key(self.access.add_key(self.olive, "ci", ["Portal"], results_only=True)[1])
        told = self.said("ci_result", FROM, ci, source_id="1", result="passed")
        self.assertNotIn("from", told)
        self.assertEqual(self.rows()[-1]["from"]["worktree"], "portal-import")


class Partial(Origins):
    def test_only_what_was_sent_is_shown_and_built(self):
        self.said("ci_result", dict(commit="4f2a9c1"), source_id="1", result="passed")
        origin = self.rows()[-1]["from"]
        self.assertEqual((origin["commit"], origin["repository"], origin["links"]), ("4f2a9c1", None, {}))
        home = "https://github.com/example/portal"
        self.said("ci_result", dict(repository=home, branch="a"), source_id="2", result="passed")
        self.assertEqual(sorted(self.rows()[-1]["from"]["links"]), ["branch", "compare", "not_checked"])
        self.said("ci_result", dict(repository=home, commit="4f2a9c1"), source_id="3", result="passed")
        self.assertEqual(sorted(self.rows()[-1]["from"]["links"]), ["commit", "not_checked"])
        self.said("ci_result", {}, source_id="4", result="passed")
        self.assertIsNone(self.rows()[-1]["from"])
        with self.assertRaisesRegex(Error, "https"):
            self.said("ci_result", dict(repository="https://[oops"), source_id="5", result="passed")
        self.check()

    def test_a_saved_set_that_is_no_longer_readable_fails_the_check(self):
        self.said("ci_result", source_id="1", result="passed")
        self.sql("UPDATE origins SET body='{'")
        with self.assertRaisesRegex(Error, "history was changed"):
            self.check()

    def test_an_issue_with_no_moves_and_a_move_that_arrived_late(self):
        self.assertEqual(self.ask("times", issue="A-1")["visits"], [])
        self.sql("DROP TABLE journal")  # As in a file that nothing has chained yet.
        self.assertEqual(self.ask("times", issue="A-1")["visits"], [])
        self.ask("set_steps", self.max, steps=STEPS)
        self.ask("move_issue", self.key, issue="A-1", to="Build")
        self.server.time += 100
        self.ask("move_issue", self.key, issue="A-1", to="Released", **{"from": "Build"}, age=90)
        self.ask("move_issue", self.key, issue="A-1", to="In review", **{"from": "Released"}, age=10**5)
        found = self.ask("times", issue="A-1")
        self.assertEqual([visit["step"]["label"] for visit in found["visits"]], ["Build", "Released"])


class Doors(Home):
    def test_the_api_the_assistant_door_and_the_command_line_take_from(self):
        headers = {"Authorization": f"Bearer {self.secret}", "Content-Type": "application/json"}

        def send(address, method="POST", **body):
            content = json.dumps(body) if body else None
            reply = self.server.browser().request(method, address, content=content, headers=headers)
            self.assertEqual(reply.status_code, 200, reply.text)
            return reply.json()

        result = dict(source_id="1", result="passed", issue="A-1")
        send("/api/v1/ci_result", project="Portal", arguments=result, id="a", **{"from": FROM})
        send(
            "/api/assistant",
            project="Portal",
            tool="link_issue",
            arguments=dict(issue="A-1", refs=["https://github.com/example/portal/issues/3"]),
            id="b",
            **{"from": dict(FROM, via="command")},
        )
        args = dict(
            data=str(self.settings.folder),
            settings=None,
            email=None,
            key_file=None,
            tool="ci_result",
            project="Portal",
            fields=json.dumps(dict(result, source_id="2")),
            id="c",
            json=True,
            said=json.dumps(dict(FROM, via="command")),
        )
        with (
            patch.object(cli, "identity", return_value=self.olive),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            cli.call(self.access, argparse.Namespace(**args))
        with (
            patch.object(cli, "identity", return_value=self.olive),
            self.assertRaisesRegex(Error, "--from"),
        ):
            cli.call(self.access, argparse.Namespace(**dict(args, said="{")))
        entries = send("/api/v1/journal?project=Portal&branch=fix%2Fimport%232", "GET")["entries"]
        self.assertEqual([row["from"]["via"] for row in entries], [None, "command", "command"])


class Narrowed(Origins):
    def test_the_journal_and_runs_are_narrowed_by_person_and_branch(self):
        self.ask("create_issue", key="B-2", title="B-2", tasks=["One"])
        self.said("ci_result", source_id="1", result="passed", issue="A-1")
        self.said("ci_result", dict(FROM, branch="other"), source_id="2", result="passed", issue="B-2")
        self.said("ci_result", FROM, self.max, source_id="3", result="passed")
        self.said("change_task", dict(FROM, branch="other"), issue="A-1", task="1", action="start")
        self.said("run_start", run="r1", name="unit tests")

        def sources(**narrow):
            return [row["source_id"] for row in self.rows(**narrow) if row["kind"] == "ci.finished"]

        self.assertEqual(sources(branch="other"), ["2"])
        self.assertEqual(sources(person="max@example.com"), ["3"])
        self.assertEqual(sources(person="dana@example.com", branch="fix/import#2"), ["1"])
        self.assertEqual(sources(person="dana@example.com", issue="B-2"), ["2"])
        self.assertEqual(self.rows(person="nobody@example.com"), [])
        self.assertEqual(self.rows(branch="none"), [])
        self.assertEqual(
            [row["kind"] for row in self.rows(branch="other")], ["ci.finished", "task.started"]
        )
        self.assertEqual(len(self.ask("runs", branch="fix/import#2")["runs"]), 1)
        self.assertEqual(self.ask("runs", branch="other")["runs"], [])
        self.assertEqual(self.ask("runs", person="max@example.com")["runs"], [])
        self.assertEqual(len(self.ask("runs", person="dana@example.com")["runs"]), 1)
        self.check()
        self.assertEqual(self.repairs(), [])
        self.sql("DELETE FROM journal_by")
        self.sql("INSERT INTO journal_by VALUES ('b:made-up',1)")
        self.check()
        self.assertEqual(len(self.repairs()), 1)
        self.assertEqual(sources(branch="other"), ["2"])
        self.assertEqual(self.rows(branch="made-up"), [])


class Times(Origins):
    def test_every_entry_says_when_it_happened_or_why_that_is_unknown(self):
        self.said("change_task", None, issue="A-1", task="1", action="start", uid="a")
        self.work.send(
            self.key, "Portal", "change_task", dict(issue="A-1", task="1", action="pause"), "b", age="x"
        )
        self.said("ci_result", None, source_id="1", result="passed", age=60)
        self.said("ci_result", None, source_id="2", result="passed", age="unknown")
        rows = self.rows()
        for row in rows:
            self.assertEqual(row["happened"] is None, row["happened_unknown"] is not None, row)
        by = {row["source_id"]: row for row in rows if row["kind"] == "ci.finished"}
        self.assertLess(by["1"]["happened"], by["1"]["received"])
        self.assertEqual(by["2"]["happened_unknown"], "sent late, time unknown")
        paused = next(row for row in rows if row["kind"] == "task.paused")
        self.assertIsNone(paused["happened"])

    def test_an_issue_says_how_long_it_spent_on_each_step_and_each_visit(self):
        self.ask("set_steps", self.max, steps=STEPS)
        self.ask("move_issue", self.key, issue="A-1", to="Build")
        self.server.time += 100
        self.ask("move_issue", self.key, issue="A-1", to="In review", **{"from": "Build"})
        self.server.time += 50
        self.ask("move_issue", self.key, issue="A-1", to="Build", **{"from": "In review"})
        self.server.time += 10
        found = self.ask("times", issue="A-1")
        self.assertEqual(
            [(visit["step"]["label"], visit["seconds"]) for visit in found["visits"]],
            [("Build", 101), ("In review", 51), ("Build", 11)],
        )
        self.assertEqual(
            [(total["label"], total["seconds"], total["at_least"]) for total in found["totals"]],
            [("Build", 112, False), ("In review", 51, False)],
        )
        self.assertEqual(found["visits"][-1]["to"], None)
        self.assertEqual(self.ask("steps", issue="A-1")["issue"]["seconds"], 12)
        # Found by its own index, however much else the issue has.
        plan = self.sql("EXPLAIN QUERY PLAN " + sqlite_times.MOVES, "A-1")
        self.assertIn("journal_moves", str(plan))

    def test_an_unknown_start_makes_the_length_unknown_and_the_total_at_least(self):
        self.ask("set_steps", self.max, steps=STEPS)
        self.ask("move_issue", self.key, issue="A-1", to="Build", age="unknown")
        self.server.time += 100
        self.ask("move_issue", self.key, issue="A-1", to="Released", **{"from": "Build"})
        self.server.time += 10
        self.ask("move_issue", self.key, issue="A-1", to="Build", **{"from": "Released"})
        self.server.time += 5
        found = self.ask("times", issue="A-1")
        self.assertEqual([visit["seconds"] for visit in found["visits"]], [None, 11, 6])
        build = found["totals"][0]
        self.assertEqual((build["label"], build["seconds"], build["at_least"]), ("Build", 6, True))

    def test_a_task_says_how_long_it_was_active_and_how_long_it_waited(self):
        self.ask("change_task", issue="A-1", task="1", action="start")
        self.server.time += 100
        self.ask(
            "change_task", issue="A-1", task="1", action="wait", text="Which?", waiting_on="max@example.com"
        )
        self.server.time += 40
        task = self.ask("times", issue="A-1")["tasks"][0]
        self.assertEqual(
            (task["status"], task["active_seconds"], task["waiting_seconds"], task["seconds"]),
            ("waiting", 101, 41, 41),
        )
        self.assertEqual(task["at_least"], False)

    def test_a_quiet_run_stops_at_its_last_word(self):
        self.ask("run_start", self.key, run="r1", name="unit tests")
        self.server.time += 99
        self.ask("run_heartbeat", self.key, run="r1")
        self.server.time += 700
        (run,) = self.ask("runs")["runs"]
        self.assertEqual((run["quiet"], run["seconds"], run["quiet_seconds"]), (True, 100, 701))
        self.assertEqual(run["since"], run["started"])

    def test_a_promise_says_since_when_and_how_long(self):
        uid = self.ask("promise", self.olive, what="Ship it", to="a client", issues=["A-1"])["promise"]
        self.server.time += 30
        found = self.ask("show_promise", promise=uid)["promise"]
        self.assertEqual((found["seconds"], found["since"] is not None), (31, True))
        self.ask("withdraw_promise", promise=uid)
        self.server.time += 500
        found = self.ask("show_promise", promise=uid)["promise"]
        self.assertEqual(found["seconds"], 32)
        json.dumps(found)


if __name__ == "__main__":
    unittest.main()
