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
    origin: object = None  # What was sent as `from`.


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


def _times(projects, caller: Caller, project: str, arguments: dict, sent: Sent) -> dict:
    return projects.times(caller, project, **arguments)


def _ci_result(projects, caller: Caller, project: str, arguments: dict, sent: Sent) -> dict:
    return projects.ci_result(caller, project, age=sent.age, **arguments)


def _runs(projects, caller: Caller, project: str, arguments: dict, sent: Sent) -> dict:
    return projects.runs(caller, project, **arguments)


def _steps(projects, caller: Caller, project: str, arguments: dict, sent: Sent) -> dict:
    return projects.steps(caller, project, **arguments)


def _set_steps(projects, caller: Caller, project: str, arguments: dict, sent: Sent) -> dict:
    return projects.set_steps(caller, project, arguments["steps"], sent.uid)


def _move_issue(projects, caller: Caller, project: str, arguments: dict, sent: Sent) -> dict:
    before = arguments.get("from")
    return projects.move_issue(
        caller, project, arguments["issue"], arguments["to"], before, sent.uid, sent.age
    )


def _promise(projects, caller: Caller, project: str, arguments: dict, sent: Sent) -> dict:
    return projects.promise(caller, project, sent.uid, **arguments)


def _decide(action: str, name: str, title: str, fields: dict) -> Operation:
    """Make one of the operations that only a signed-in person uses on a promise."""

    def run(projects, caller: Caller, project: str, arguments: dict, sent: Sent) -> dict:
        return projects.decide_promise(caller, project, action, sent.uid, days=sent.days, **arguments)

    inputs = _inputs(title, dict(promise=TEXT("The promise's ID."), **fields), ("promise",))
    return Operation(name, inputs, Action.CHANGE, "write", True, run)


def _promises(projects, caller: Caller, project: str, arguments: dict, sent: Sent) -> dict:
    return projects.promises(caller, project, **arguments)


def _show_promise(projects, caller: Caller, project: str, arguments: dict, sent: Sent) -> dict:
    return projects.show_promise(caller, project, arguments["promise"])


def _report(method: str, title: str, fields: dict, required: tuple[str, ...]) -> Operation:
    """Make one of the operations that a timer sends. Sending one again adds nothing."""

    def send(projects, caller: Caller, project: str, arguments: dict, sent: Sent) -> dict:
        return getattr(projects, method)(caller, project, age=sent.age, **arguments)

    return Operation(method, _inputs(title, fields, required), Action.REPORT, "results", False, send)


TEXT, NUMBER = mcp.text, dict(type="integer", minimum=0)
ONE_ISSUE = TEXT("Only this issue: its key, or its full title.")
RUN = TEXT("The run's own ID. Use the same one from start to finish.")

OPERATIONS = (
    _tool("find_issues", Action.READ),
    _tool("show_issue", Action.READ),
    _tool("create_issue", Action.CHANGE),
    _tool("add_tasks", Action.CHANGE),
    _tool("change_task", Action.CHANGE),
    _tool("send_update", Action.CHANGE),
    Operation(
        "journal",
        _inputs(
            "Read the journal",
            dict(
                issue=ONE_ISSUE,
                person=TEXT("Only what this person's work sent: their email address."),
                branch=TEXT("Only what came from this branch."),
                newest=dict(type="boolean", description="Newest first."),
                after=NUMBER,
                before=dict(type="integer", minimum=1, description="With newest, the last page's next."),
                limit=dict(type="integer", minimum=1),
            ),
        ),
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
    Operation(
        "runs",
        _inputs(
            "See what is running",
            dict(issue=ONE_ISSUE, person=TEXT("Email address."), branch=TEXT("Branch name.")),
        ),
        Action.READ,
        "read",
        False,
        _runs,
    ),
    Operation(
        "times",
        _inputs("See how long an issue has taken", dict(issue=ONE_ISSUE), ("issue",)),
        Action.READ,
        "read",
        False,
        _times,
    ),
    _report(
        "run_start",
        "Start a run",
        dict(
            run=RUN,
            name=TEXT("What is running, in a few words."),
            issue=TEXT("Issue key."),
            branch=TEXT("Branch name."),
            worktree=TEXT("The worktree's folder name, never a path."),
            total=dict(type="integer", minimum=0, description="How many items there are, if known."),
        ),
        ("run", "name"),
    ),
    _report(
        "run_heartbeat",
        "Report that a run is alive",
        dict(run=RUN, progress=dict(type="object", description="done and total, both counted.")),
        ("run",),
    ),
    _report(
        "run_finish",
        "Finish a run",
        dict(
            run=RUN,
            result=TEXT("How it ended.", enum=["passed", "failed", "cancelled", "unknown"]),
            name=TEXT("What ran, if the start never arrived."),
            data=dict(type="object", description="Counts such as passed, failed and skipped."),
        ),
        ("run", "result"),
    ),
    Operation(
        "steps",
        _inputs("See the project's steps", dict(issue=ONE_ISSUE)),
        Action.READ,
        "read",
        False,
        _steps,
    ),
    Operation(
        "set_steps",
        _inputs(
            "Set the project's steps",
            dict(
                steps=dict(
                    type="array",
                    items=dict(type="object"),
                    description="In order. Each has label, meaning and, to keep it, id.",
                )
            ),
            ("steps",),
        ),
        Action.APPROVE,
        "write",
        True,
        _set_steps,
    ),
    Operation(
        "move_issue",
        _inputs(
            "Move an issue to a step",
            {
                "issue": TEXT("Issue key."),
                "to": TEXT("The step's label or ID."),
                "from": TEXT("The step it is on now. Leave out if it is on none."),
            },
            ("issue", "to"),
        ),
        Action.CHANGE,
        "write",
        False,
        _move_issue,
    ),
    Operation(
        "promise",
        _inputs(
            "Record a promise",
            dict(
                what=TEXT("What was promised, in one line."),
                by=TEXT("Email of who promised. Leave out for yourself."),
                to=TEXT("Who it was promised to: an email address or a name."),
                date=TEXT("By when, as YYYY-MM-DD."),
                issues=dict(type="array", items=dict(type="string"), description="The issues behind it."),
                meeting=TEXT("The meeting it came from, in one line."),
            ),
            ("what", "to", "issues"),
        ),
        Action.CHANGE,
        "write",
        False,
        _promise,
    ),
    _decide("confirm", "confirm_promise", "Confirm a promise", {}),
    _decide(
        "change",
        "change_promise",
        "Change a promise",
        dict(what=TEXT("The new words."), date=TEXT("The new date as YYYY-MM-DD, or none.")),
    ),
    _decide("withdraw", "withdraw_promise", "Withdraw a promise", {}),
    Operation(
        "promises",
        _inputs(
            "List promises",
            dict(
                mine=TEXT("Only yours.", enum=["to me", "by me"]),
                issue=ONE_ISSUE,
                after=NUMBER,
                limit=dict(type="integer", minimum=1),
            ),
        ),
        Action.READ,
        "read",
        False,
        _promises,
    ),
    Operation(
        "show_promise",
        _inputs("See where a promise stands", dict(promise=TEXT("The promise's ID.")), ("promise",)),
        Action.READ,
        "read",
        False,
        _show_promise,
    ),
)
BY_NAME = {operation.name: operation for operation in OPERATIONS}
