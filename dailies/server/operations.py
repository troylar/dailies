"""Everything a program can ask of one project, in one table.

/api/v1, the assistant tools and the command line all go through it, so that a person and a key get the
same rules whichever way they ask. A new operation is added here and nowhere else.
"""

from collections.abc import Callable
from dataclasses import dataclass

from .. import mcp
from . import stamps
from .access import Caller
from .roles import Action

# What a key needs: "read" any key, "write" a key that may change, "results" the least that may add results.
SCOPES = ("read", "write", "results")


@dataclass(frozen=True)
class Sent:
    """How a change arrived: its ID, how long it waited and how long its receipt is kept."""

    uid: str = ""
    age: object = stamps.NOT_SAID
    days: int = 90


@dataclass(frozen=True)
class Operation:
    name: str
    inputs: mcp.Tool
    role: Action
    scope: str
    person_only: bool
    handler: Callable[..., dict]

    @property
    def writes(self) -> bool:
        return self.role != Action.READ


def _tool(name: str, role: Action) -> Operation:
    def run(projects, caller: Caller, project: str, arguments: dict, sent: Sent) -> dict:
        if role == Action.READ:
            return projects.call(caller, project, name, arguments)
        return projects.send(caller, project, name, arguments, sent.uid, days=sent.days, age=sent.age)

    scope = "read" if role == Action.READ else "write"
    return Operation(name, mcp.TOOLS[name], role, scope, False, run)


def _inputs(title: str, fields: dict, required: tuple[str, ...] = ()) -> mcp.Tool:
    return mcp.Tool(None, title, title, fields, required)


def _journal(projects, caller: Caller, project: str, arguments: dict, sent: Sent) -> dict:
    return projects.journal(caller, project, **arguments)


def _ci_result(projects, caller: Caller, project: str, arguments: dict, sent: Sent) -> dict:
    return projects.ci_result(caller, project, age=sent.age, **arguments)


TEXT, NUMBER = mcp.text, dict(type="integer", minimum=0)

OPERATIONS = (
    _tool("find_issues", Action.READ),
    _tool("show_issue", Action.READ),
    _tool("create_issue", Action.CHANGE),
    _tool("add_tasks", Action.CHANGE),
    _tool("change_task", Action.CHANGE),
    _tool("send_update", Action.CHANGE),
    Operation(
        "journal",
        _inputs("Read the journal", dict(after=NUMBER, limit=dict(type="integer", minimum=1))),
        Action.READ,
        "read",
        False,
        _journal,
    ),
    Operation(
        "ci_result",
        _inputs(
            "Add a CI result",
            dict(
                source_id=TEXT("The run's own number and attempt, such as 3318:1."),
                result=TEXT("How it ended.", enum=["passed", "failed", "cancelled", "unknown"]),
                name=TEXT("The name of the check."),
                commit=TEXT("The commit that was tested."),
                link=TEXT("An https address of the run."),
                issue=TEXT("Issue key."),
                branch=TEXT("Branch name."),
                data=dict(type="object", description="Counts such as passed, failed and skipped."),
            ),
            ("source_id", "result"),
        ),
        Action.REPORT,
        "results",
        False,
        _ci_result,
    ),
)
BY_NAME = {operation.name: operation for operation in OPERATIONS}
