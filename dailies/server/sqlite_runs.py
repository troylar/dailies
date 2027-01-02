"""Results and runs that programs report."""

from .. import mcp, status_updates
from ..storage import Store
from ..tracker import Error, require
from . import sqlite_journal, stamps
from .access import Caller

# What a second report of the same result must repeat. Times are left out, because they are worked out
# again from how long the report waited.
SAME = ("result", "sentence", "issue", "branch", "evidence", "data")


def _moment(received: float, age: object) -> str | None:
    """Return when something happened, from how long its report waited on the way."""
    if age is stamps.NOT_SAID:
        return status_updates.utc(received)
    found = stamps.true_time(received, age).get("happened_at")
    return None if found is None else status_updates.utc(found)


def _actor(entry: mcp.Caller, caller: Caller, ci: bool) -> dict:
    kind = "ci" if ci else "agent" if caller.key else "person"
    found = dict(type=kind, name=entry.actor, key_id=caller.key or None)
    return dict(actor=found, **{"for": dict(id=caller.person, email=entry.user)})


def _source(caller: Caller, ci: bool) -> str:
    """The server says where a report came from, by the key that sent it."""
    return "ci" if ci else "assistant" if caller.key else "person"


def _told(entry: dict, ci: bool) -> dict:
    """A results-only key reads nothing, so it learns only that its report was kept."""
    if not ci:
        return entry
    return {name: entry[name] for name in ("entry", "kind", "result", "run", "source_id")}


def _issue(store: Store, entry: mcp.Caller, issue: str | None) -> dict | None:
    if issue is None:
        return None
    detail = dict(key=mcp.one_issue(store.db, issue, entry.project), tasks=[])
    store.identify(detail)
    return dict(key=detail["key"], id=detail["issue_id"])


def _link(value: str | None) -> str | None:
    # A page shows this as a link, so nothing but a web address may get through.
    require(value is None or value.startswith("https://"), "Send link as an https address.")
    return value


def ci_result(
    store: Store,
    entry: mcp.Caller,
    caller: Caller,
    *,
    ci: bool,
    source_id: str,
    result: str,
    age: object = stamps.NOT_SAID,
    name: str = "CI",
    commit: str | None = None,
    link: str | None = None,
    issue: str | None = None,
    branch: str | None = None,
    data: dict | None = None,
) -> dict:
    now = store.clock()
    evidence = {key: value for key, value in (("commit", commit), ("link", _link(link))) if value}
    with store.transaction():
        try:
            about = _issue(store, entry, issue)
        except Error:
            if not ci:
                raise
            about = None  # Saying that no issue has this key would tell it which keys exist.
        given = dict(
            _actor(entry, caller, ci),
            kind="ci.finished",
            sentence=f"{name} {result}",
            result=result,
            issue=about,
            branch=branch,
            finished=_moment(now, age),
            source=_source(caller, ci),
            source_id=source_id,
            basis="ci" if ci else "stated",
            evidence=evidence or None,
            data=dict(data or {}, name=name),
        )
        project = entry.project_id
        return _told(sqlite_journal.add(store.db, project, given, now, same=SAME), ci)
