"""One table of operations, the same rules for a person and a key, and /api/v1."""

import argparse
import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from unittest.mock import patch

from dailies import mcp
from dailies.tracker import Error

try:
    from dailies.server import cli, operations, web
    from dailies.server.access import Refused
    from dailies.server.roles import Action, Role
    from tests.test_server_backups import Home
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

# What programs and pages can ask for that is not in the table yet. This list may only get shorter.
NOT_YET = frozenset(
    {
        "GET /api/session",
        "GET /api/projects",
        "GET /api/issue",
        "GET /api/issues",
        "GET /api/plan",
        "GET /api/client",
        "GET /api/client/edit",
        "GET /api/people",
        "GET /api/keys",
        "GET /api/log",
        "GET /api/work",
        "GET /api/project",
        "POST /api/projects",
        "POST /api/task",
        "POST /api/note",
        "POST /api/answer",
        "POST /api/plan/approve",
        "POST /api/client/preview",
        "POST /api/client/share",
        "POST /api/people",
        "POST /api/people/remove",
        "POST /api/people/invite",
        "POST /api/people/sign-out",
        "POST /api/keys",
        "POST /api/keys/remove",
        "POST /api/passkey/offer",
        "POST /api/passkey/add",
        "POST /api/passkey/ask",
        "POST /api/passkey/use",
        "tool link_issue",
        "tool record_commit",
        "tool read_settings",
        "tool change_setting",
    }
)
# How the server is reached: signing in, the list of projects a key can open, and the two doors to the table.
DOORS = {
    "GET /api/assistant",
    "POST /api/assistant",
    "GET /api/v1/{name}",
    "POST /api/v1/{name}",
    "GET /api/sign-in",
    "POST /api/sign-in",
    "POST /api/sign-out",
    "GET /sign-in/{provider}",
    # The promise pages. Their address names no project, so they run promises and show_promise on each.
    "GET /api/promises",
    "GET /api/promise",
    "GET /promises/{promise:path}",
}


class Table(Home):
    def test_everything_outside_the_table_is_listed_by_name(self):
        app = web.Site(self.settings, clock=self.server.clock).app
        routes = {
            f"{method} {route.path}"
            for route in app.routes
            if route.path not in web.FILES
            for method in route.methods - {"HEAD"}
        }
        tools = {f"tool {name}" for name in (set(mcp.TOOLS) | {"link_issue", "record_commit"})}
        covered = DOORS | {f"tool {name}" for name in operations.BY_NAME}
        self.assertEqual((routes | tools) - covered, set(NOT_YET))

    def test_every_operation_has_a_command_and_a_scope(self):
        parser = cli.parser()
        for operation in operations.OPERATIONS:
            with self.subTest(operation.name):
                found = parser.parse_args(["call", operation.name, "--project", "Portal"])
                self.assertEqual(found.tool, operation.name)
                self.assertIn(operation.scope, operations.SCOPES)
                self.assertEqual(operation.scope == "read", operation.role == Action.READ)
                self.assertEqual(operation.scope == "results", operation.role == Action.REPORT)

    def arguments(self, name: str, who: str) -> dict:
        return {
            "find_issues": {},
            "show_issue": dict(issue="A-1"),
            "create_issue": dict(key=f"N-{who}", title=f"New for {who}"),
            "add_tasks": dict(issue="A-1", tasks=[f"Task for {who}"]),
            "change_task": dict(issue="A-1", task="1", action="start" if who == "person" else "done"),
            "send_update": dict(id=f"u-{who}", issue_key="A-1", data=dict(text="Hi")),
            "journal": {},
            "ci_result": dict(source_id=f"{who}:1", result="passed"),
            "runs": {},
            "times": dict(issue="A-1"),
            "run_start": dict(run=f"run-{who}", name="unit tests"),
            "run_heartbeat": dict(run=f"run-{who}"),
            "run_finish": dict(run=f"run-{who}", result="passed"),
            "steps": {},
            "set_steps": dict(
                steps=[dict(label=who, meaning="active"), dict(label="Done", meaning="done")]
            ),
            "move_issue": dict(issue="A-1", to="Done"),
            "promise": dict(what=f"By {who}", to="a client", issues=["A-1"]),
            "confirm_promise": dict(promise=self.promised),
            "change_promise": dict(promise=self.promised, date="2027-03-01"),
            "withdraw_promise": dict(promise=self.promised),
            "promises": {},
            "show_promise": dict(promise=self.promised),
        }[name]

    def test_a_key_and_a_person_get_what_the_table_says(self):
        dana = self.access.act_as("dana@example.com")
        writes = self.access.add_key(dana, "writes", ["Portal"])[1]
        reads = self.access.add_key(dana, "reads", ["Portal"], read_only=True)[1]
        results = self.access.add_key(dana, "ci", ["Portal"], results_only=True)[1]
        callers = {
            "person": (dana, {"read", "write", "results"}),
            "key": (self.access.use_key(writes), {"read", "write", "results"}),
            "readkey": (self.access.use_key(reads), {"read"}),
            "resultskey": (self.access.use_key(results), {"results"}),
        }
        steps = [dict(label="Doing", meaning="active"), dict(label="Done", meaning="done")]
        for name in ("Portal", "Field"):
            self.work.operate(self.olive, name, "set_steps", dict(steps=steps), operations.Sent(name))
        made = dict(what="Made up", by="dana@example.com", to="a client", issues=["A-1"])
        self.promised = self.work.operate(dana, "Portal", "promise", made, operations.Sent("made"))[
            "promise"
        ]
        for operation in operations.OPERATIONS:
            for who, (caller, may) in callers.items():
                with self.subTest(operation=operation.name, who=who):

                    def ask(operation=operation, who=who, caller=caller):
                        arguments = self.arguments(operation.name, who)
                        sent = operations.Sent(f"{who}-{operation.name}")
                        return self.work.operate(caller, "Portal", operation.name, arguments, sent)

                    if operation.person_only and caller.key:
                        self.assertRaisesRegex(Error, "Only a person", ask)
                        continue
                    # Dana is a member of the project, not a manager.
                    refused = operation.scope not in may or operation.role == Action.APPROVE
                    if refused:
                        self.assertRaises(Refused, ask)
                    else:
                        self.assertIsInstance(ask(), dict)
                    with self.assertRaises(Refused):
                        self.work.operate(
                            caller,
                            "Field",
                            operation.name,
                            self.arguments(operation.name, who),
                            operations.Sent(f"{who}-field"),
                        )

    def test_an_operation_for_a_person_refuses_a_key(self):
        only = replace(operations.BY_NAME["journal"], person_only=True)
        secret = self.access.add_key(self.olive, "mine", ["Portal"])[1]
        with patch.dict(operations.BY_NAME, journal=only):
            self.assertIn("entries", self.work.operate(self.olive, "Portal", "journal", {}))
            with self.assertRaisesRegex(Error, "Only a person"):
                self.work.operate(self.access.use_key(secret), "Portal", "journal", {})
        with self.assertRaisesRegex(Error, "Unknown operation"):
            self.work.operate(self.olive, "Portal", "delete_everything", {})

    def test_the_command_runs_an_operation(self):
        args = dict(
            tool="ci_result",
            project="Portal",
            id="",
            fields=json.dumps(dict(source_id="9:1", result="failed")),
            data=str(self.settings.folder),
            settings=None,
            key_file=None,
            json=True,
            said="{}",
        )
        with redirect_stdout(io.StringIO()) as said:
            with patch.object(cli, "identity", return_value=self.olive):
                cli.call(self.access, argparse.Namespace(**args))
        self.assertEqual(json.loads(said.getvalue())["result"], "failed")


class Api(Home):
    def setUp(self):
        super().setUp()
        self.secret = self.access.add_key(self.olive, "runner", ["Portal"])[1]
        self.browser = self.server.browser()
        self.browser.sign_in("dana@example.com", 2, invite=self.server.invite(self, "dana@example.com"))
        self.access.set_role(self.olive, "dana@example.com", "Field", Role.MEMBER, "Dana")

    def keyed(self, method, name, body=None, query="", secret=None):
        headers = {"Authorization": f"Bearer {secret or self.secret}", "Content-Type": "application/json"}
        content = None if body is None else json.dumps(body)
        address = f"/api/v1/{name}{query}"
        reply = self.server.browser().request(method, address, content=content, headers=headers)
        return reply.status_code, reply.json()

    def test_a_key_reads_and_adds(self):
        result = dict(source_id="3318:1", result="passed", name="tests", issue="A-1", commit="abc123")
        body = dict(project="Portal", arguments=result, id="x")
        status, first = self.keyed("POST", "ci_result", body)
        self.assertEqual((status, first["kind"], first["basis"]), (200, "ci.finished", "stated"))
        self.assertEqual(self.keyed("POST", "ci_result", body | dict(age=120))[1], first)
        changed = dict(body, arguments=result | dict(result="failed"))
        status, refused = self.keyed("POST", "ci_result", changed)
        self.assertEqual(status, 400)
        self.assertIn("already recorded differently", refused["error"])
        status, page = self.keyed("GET", "journal", query="?project=Portal&after=0&limit=200")
        self.assertEqual(status, 200)
        self.assertEqual([row["source_id"] for row in page["entries"]].count("3318:1"), 1)

    def test_what_is_refused(self):
        for status, method, name, body, query, needle in (
            (400, "GET", "nothing", None, "?project=Portal", "Unknown operation"),
            (400, "GET", "ci_result", None, "?project=Portal", "Send this with POST"),
            (400, "GET", "journal", None, "?project=Portal&after=x", "Use a number"),
            (400, "GET", "journal", None, "?project=Portal&color=red", "Unknown argument"),
            (403, "GET", "journal", None, "?project=Field", ""),
            (400, "POST", "ci_result", dict(project="Portal"), "", "Send an object in arguments"),
        ):
            with self.subTest(name=name, query=query, body=body):
                found, answer = self.keyed(method, name, body, query)
                self.assertEqual(found, status, answer)
                self.assertIn(needle, answer["error"])
        self.assertEqual(self.keyed("POST", "ci_result", {}, secret="wrong")[0], 401)
        self.assertEqual(self.keyed("GET", "journal", query="?project=Portal", secret="wrong")[0], 401)
        link = dict(source_id="1:1", result="passed", link="javascript:alert(1)")
        status, answer = self.keyed("POST", "ci_result", dict(project="Portal", arguments=link))
        self.assertEqual(status, 400)
        self.assertIn("https", answer["error"])

    def test_a_signed_in_page_uses_the_same_door(self):
        page = self.browser.get("/api/v1/journal", project="Portal")
        self.assertEqual(page.status_code, 200)
        self.assertTrue(page.json()["entries"])
        stranger = self.server.browser()
        self.assertEqual(stranger.get("/api/v1/journal", project="Portal").status_code, 401)
        body = dict(project="Portal", arguments=dict(source_id="5:1", result="passed"))
        reply = self.browser.post("/api/v1/ci_result", body)
        entry = reply.json()
        self.assertEqual(
            (reply.status_code, entry["source"], entry["actor"]["type"]), (200, "person", "person")
        )
        # A change without the page's own headers is refused, whoever it comes from.
        self.assertEqual(self.browser.post("/api/v1/ci_result", body, Origin="https://x").status_code, 400)


if __name__ == "__main__":
    unittest.main()
