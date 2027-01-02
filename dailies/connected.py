"""Use projects on a shared server with the same commands, hooks and assistant tools as local ones.

Every change is saved on this computer first, with its own ID, and then sent. If the server cannot be
reached it waits here. The server recognizes an ID it has seen, so sending twice changes nothing twice.
"""

import getpass
import json
import os
import shlex
import sys
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from . import (
    branch_distance,
    git_hook,
    mcp,
    privacy,
    projects,
    reporting,
    server_link,
    server_wire,
    status_updates,
    sync_publish,
    vault,
)
from .outbox import Change, Connection, Outbox, exists
from .server_wire import BadKey, Declined, Line, Unreachable
from .storage import Store
from .tracker import Error, require

READS = ("find_issues", "show_issue")
TOOLS = (*READS, "create_issue", "add_tasks", "change_task", "send_update")
GIVE_UP = 5  # Tries before a change that breaks the server is set aside, so later ones can continue.
BUDGET = 30  # Seconds that one command may spend on sending older changes.
VERBS = {verb: name for name, (verb, _) in mcp.ACTIONS.items() if verb != "result"}
# What each command line option means for the server. Anything else is refused, never ignored.
COMMON = {"user", "agent", "detail", "id"}


def answer_note(
    project: str, *, sent: bool, waiting: int = 0, as_of: float | None = None, untimed: int = 0
) -> dict:
    note: dict = dict(project=project, sent=sent)
    if untimed:
        note["time"] = f"The server saved {untimed} change(s) without their time: sent late, time unknown."
    if waiting:
        note["waiting"] = waiting
    if as_of is not None:
        note["copy_from"] = status_updates.utc(as_of)
    if not sent:
        note["message"] = "Saved on this computer. It is sent when the server can be reached."
    return note


def _git(directory: str, *args: str) -> str | None:
    try:
        return branch_distance.read(directory, *args)
    except Error:
        return None


def _session() -> dict:
    """Name the assistant and its session where its own environment does. Nothing is inferred."""
    if os.environ.get("CLAUDECODE") == "1":
        return dict(tool="claude", session=os.environ.get("CLAUDE_CODE_SESSION_ID"))
    if thread := os.environ.get("CODEX_THREAD_ID"):
        return dict(tool="codex", session=thread)
    return {}


def _sendable(name: str, value: str | None) -> bool:
    """Say whether the server will keep this part. One it refuses would take the whole change with it."""
    longest = dict(branch=200, repository=300).get(name, 100)
    if not value or len(value) > longest or not value.isprintable():
        return False
    if name == "worktree" and (value in (".", "..") or {"/", "\\"} & set(value)):
        return False
    if name == "branch" and (value.startswith("/") or "\\" in value):
        return False
    try:
        privacy.screen({name: value}, "from")
    except Error:
        return False
    return True


def came_from(directory: str, arguments: dict, via: str = "") -> dict:
    """Return what this computer knows about where a change is being made: names, never a path."""
    found = _session()
    # An assistant that runs a command chose to send it. Anything else was typed.
    via = via or ("skill" if found else "command")
    if remote := current_remote(directory):
        found["repository"] = f"https://{remote}"
    if top := _git(directory, "rev-parse", "--show-toplevel"):
        found["worktree"] = Path(top).name
        found["branch"] = _git(directory, "symbolic-ref", "--short", "-q", "HEAD")
        found["commit"] = _git(directory, "rev-parse", "--verify", "-q", "HEAD")
    named = arguments.get("branch")
    if named and named != found.get("branch"):
        found["branch"], found["commit"] = named, None
    return dict({name: value for name, value in found.items() if _sendable(name, value)}, via=via)


class Desk:
    """Everything one command needs to use the connected projects."""

    def __init__(self, box: Outbox, path: str, directory: str = "."):
        self.box, self.path, self.directory = box, path, directory
        self.untimed = 0  # Changes the server saved without their time.
        self.about: dict = {}  # What every report of one run says about itself, such as its branch.
        self.lines: dict[str, Line] = {}
        self.down: dict[str, Error] = {}

    def close(self) -> None:
        for line in self.lines.values():
            line.close()

    def line(self, row: Connection) -> Line:
        if row.project not in self.lines:
            try:
                self.lines[row.project] = server_wire.open_line(row)
            except (Unreachable, BadKey):
                raise
            except Error as error:
                # A missing key file or an old OpenSSL can be fixed. Nothing waiting may be lost.
                raise Unreachable(str(error)) from error
        return self.lines[row.project]

    def _ask(self, row: Connection, tool: str, arguments: dict, uid: str, age: float | None = None) -> dict:
        arguments = dict(arguments)
        origin = arguments.pop("_from", None)  # Kept with a waiting change, as it was when it was made.
        body = dict(id=uid, project=row.project, tool=tool, arguments=arguments)
        if origin:
            body["from"] = origin
        if age is not None:
            body["age"] = age  # How long it waited here. The server's own clock does the rest.
        try:
            if trouble := self.down.get(row.project):
                raise trouble  # Do not wait for the same silence again in one command.
            answer = self.line(row).ask("POST", body)
        except (Unreachable, BadKey) as error:
            self.down[row.project] = error
            self.box.reached(row.project, str(error))
            raise
        except Declined:
            self.box.reached(row.project, at=time.time())
            raise
        self.box.reached(row.project, at=time.time())
        return answer

    # Sending

    def _deliver(self, row: Connection, change: Change) -> dict | None:
        """Send one change. Return its answer, or None if the server refused it for good."""
        try:
            age = time.time() - change.at
            answer = self._ask(row, change.tool, change.arguments, change.id, age)
        except Declined as error:
            self.box.refuse(change.id, str(error))
            return None
        except Unreachable as error:
            if error.broken and self.box.tried(change) >= GIVE_UP:
                self.box.refuse(change.id, f"The server failed {GIVE_UP} times: {error}")
                return None
            raise
        self.box.sent(change.id)
        self.untimed += "time" in answer
        self.learn(row, answer)
        return answer

    def flush(self, row: Connection, until: str = "") -> dict | None:
        """Send waiting changes in order. Return the answer to one of them if it was asked for."""
        start = None
        while change := self.box.next(row.project):
            if start is not None and time.monotonic() - start > BUDGET:
                raise Unreachable("Older changes are still being sent.")
            start = start or time.monotonic()
            answer = self._deliver(row, change)
            if change.id == until:
                return answer
        return None

    def change(
        self,
        row: Connection,
        tool: str,
        arguments: dict,
        *,
        watched: bool = True,
        via: str = "",
        origin: dict | None = None,
    ) -> dict:
        """Save one change here, then send it with everything that waits before it.

        A refusal is raised if somebody is watching. Otherwise it stays in the list of refused changes.
        """
        bound = os.environ.get("DAILIES_FEATURE") if os.environ.get("DAILIES_SESSION") else None
        require(not bound, f"This assistant session works on {bound} only. Nothing changed.")
        arguments = dict(arguments, _from=origin or came_from(self.directory, self.about | arguments, via))
        uid = self.box.add(row, tool, arguments)
        try:
            answer = self.flush(row, uid)
            if answer is None and not (refused := self._refusal(row, uid)):
                # Another command on this computer sent it a moment ago. The server repeats its answer.
                answer = self._ask(row, tool, arguments, uid)
        except (Unreachable, BadKey) as error:
            waiting = len(self.box.changes(row.project, refused=False))
            note = answer_note(row.project, sent=False, waiting=waiting)
            return dict(result="saved here", server=dict(note, reason=str(error)))
        if answer is None:
            if not watched:
                note = answer_note(row.project, sent=True, untimed=self.untimed)
                return dict(result="refused", reason=refused, server=note)
            self.box.sent(uid)
            raise Error(f"{refused} Nothing changed on the server.")
        return dict(answer, server=answer_note(row.project, sent=True, untimed=self.untimed))

    def _refusal(self, row: Connection, uid: str) -> str | None:
        rows = self.box.changes(row.project, refused=True)
        return next((change.refused for change in rows if change.id == uid), None)

    # Reading

    def read(self, row: Connection, tool: str, arguments: dict) -> dict:
        request = json.dumps([tool, arguments], sort_keys=True)
        try:
            self.flush(row)
            answer = self._ask(row, tool, arguments, "read")
        except Declined as error:
            if error.access:
                self.box.forget(row.project)
            raise
        except BadKey:
            self.box.forget(row.project)
            raise
        except Unreachable as error:
            saved = self.box.copied(row.project, request) if row.copies else None
            waiting = len(self.box.changes(row.project, refused=False))
            require(saved, f"{error} There is no saved copy of this. {waiting} changes wait to be sent.")
            answer, at = saved
            note = answer_note(row.project, sent=True, waiting=waiting, as_of=at, untimed=self.untimed)
            return dict(answer, server=dict(note, reason=str(error)))
        self.box.copy(row, request, answer)
        self.learn(row, answer)
        return dict(answer, server=answer_note(row.project, sent=True))

    def learn(self, row: Connection, answer: dict) -> None:
        found = {each["key"]: each["title"] for each in answer.get("issues", [])}
        if "title" in answer:
            found[answer.get("key") or answer["issue"]] = answer["title"]
        if found:
            self.box.learn(row.project, found)

    # Deciding where a command belongs

    def here(self) -> str | None:
        """Return the connected project of the current repository."""
        remote = current_remote(self.directory)
        return self.box.repository_project(remote) if remote else None

    def _local(self, issue: str) -> tuple[str | None, set[str]]:
        """Return the local project that has this key or title, and those that moved to a server."""
        if not Path(self.path).expanduser().is_file():
            return None, set()
        with closing(Store(self.path, read_only=True, existing=True).db) as db:
            rows = db.execute(
                """SELECT DISTINCT project FROM summaries WHERE feature=?1 COLLATE NOCASE
                   OR json_extract(body,'$.title')=?1 COLLATE NOCASE""",
                (issue.strip(),),
            ).fetchall()
        found = [(name, self.box.connection(name)) for (name,) in rows]
        local = next((name for name, connected in found if not connected), None)
        return local, {connected.project for _, connected in found if connected}

    def _search(self, issue: str) -> set[str]:
        """Ask one server for an issue this computer has not seen.

        Never ask several. What somebody typed may belong to other work, or only to this computer.
        """
        rows, here = self.box.connections(), self.here()
        if here:
            rows = [self.box.connection(here)]
        elif not git_hook.KEY.fullmatch(issue.strip()):
            return set()
        require(
            len(rows) == 1,
            f"{issue} is not on this computer. Run this inside its repository, or open its project first"
            " with dailies list --project NAME.",
        )
        try:
            self.learn(rows[0], self._ask(rows[0], "show_issue", dict(issue=issue), "read"))
        except Declined as error:
            if error.access:
                raise  # The project is on that server. Never fall back to work on this computer.
            return set()
        except (Unreachable, BadKey):
            pass  # It is not on this computer, so it can only be there.
        return {rows[0].project}

    def owner(self, issue: str) -> Connection | None:
        """Return the connected project that has this issue, or None for local work."""
        local, moved = self._local(issue)
        held = self.box.holders(issue) | moved
        if not local and not held:
            held = self._search(issue)
        if local and held:
            here = self.here()
            linked = here in held or projects_here(self.path, self.directory) == local
            require(
                linked,
                f"{issue} exists in {local} on this computer and in {', '.join(sorted(held))} on a server."
                " Nothing changed. Run this inside the repository linked to the one you mean.",
            )
            return self.box.connection(here) if here in held else None
        if len(held) > 1 and (here := self.here()) in held:
            held = {here}
        require(len(held) < 2, f"{issue} exists in {', '.join(sorted(held))}. Name the project.")
        return self.box.connection(held.pop()) if held else None

    def route(self, tool: str, arguments: dict, limit: str | None = None) -> tuple[Connection | None, dict]:
        """Return the connection for one assistant tool, or None for local Dailies."""
        wanted = arguments.get("project")
        if limit and wanted and self.box.connection(limit):
            same = isinstance(wanted, str) and wanted.casefold() == limit.casefold()
            require(same, f"This connection is limited to {limit}. Nothing changed.")
        named = limit or wanted
        rest = {name: value for name, value in arguments.items() if name not in ("project", "new_project")}
        if named:
            return self.box.connection(named), rest
        if issue := arguments.get("issue") or arguments.get("issue_key"):
            return self.owner(issue), rest
        if tool == "create_issue":
            return self.box.connection(self.here()), rest
        return None, rest

    def tool(self, tool: str, arguments: dict, limit: str | None = None, via: str = "") -> dict | None:
        """Run an assistant tool on a server, or return None if it belongs to this computer."""
        if tool not in TOOLS:
            return None
        row, rest = self.route(tool, arguments, limit)
        if row is None:
            return None
        if tool in READS:
            return self.read(row, tool, rest)
        if tool == "send_update":
            if rest.get("kind", "note") == "note":
                rest.setdefault("happened_at", status_updates.utc(time.time()))
            require(status_updates.short(rest.get("id"), 100), "Use an id of up to 100 characters.")
        return self.change(row, tool, rest, via=via)


def current_remote(directory: str = ".") -> str | None:
    try:
        return projects.origin(directory)
    except Error:
        return None


def projects_here(path: str, directory: str) -> str | None:
    if not Path(path).expanduser().is_file():
        return None
    with closing(Store(path, read_only=True, existing=True).db) as db:
        return projects.current(db, directory)["project"]


def with_desk(path: str, work: Callable[[Desk], dict | None]) -> dict | None:
    """Run something with the connected projects. Without a connection, do nothing."""
    if not exists(path):
        return None
    with closing(Outbox(path)) as box, closing(Desk(box, path)) as desk:
        return work(desk) if box.connections() else None


# Commands that work on one issue


def translate(action: str, key: str, opts: dict) -> tuple[str, dict]:
    """Return the server's tool for a command. Refuse an option it cannot keep."""
    used = {name for name, value in opts.items() if value not in (None, False, [])}
    fields: dict = dict(issue=key)
    if action in (*VERBS, "result"):
        require(opts.get("id") is not None, f"Name the task. {action} works on one task of a server issue.")
        known = COMMON | {"on", "outcome"}
        fields |= dict(task=str(opts["id"]), action=opts.get("outcome") or VERBS[action])
        fields |= {
            name: opts[old] for name, old in (("text", "detail"), ("waiting_on", "on")) if opts.get(old)
        }
        tool = "change_task"
    elif action == "note":
        known = COMMON - {"id"}
        fields = dict(issue_key=key, data=dict(text=opts["detail"]))
        tool = "send_update"
    elif action == "add":
        known = COMMON | {"name", "parent", "milestone", "test"}
        fields |= dict(tasks=[opts["name"]], test=opts["test"])
        if group := opts["parent"] or opts["milestone"]:
            fields["group"] = str(group)
        tool = "add_tasks"
    elif action == "show":
        known, tool = COMMON, "show_issue"
    elif action == "link":
        known = COMMON - {"id"} | {"refs"}
        tool = "link_issue"
    else:
        raise Error(
            f"{key} is on a server, where dailies {action} is not available yet. Nothing changed."
            " Use show, plan, add, link, start, done, wait, pause, drop, reopen, result, note or post."
        )
    extra = ", ".join("--" + name.replace("_", "-") for name in sorted(used - known))
    require(not extra, f"{extra} is not available for an issue on a server yet. Nothing changed.")
    if tool == "link_issue":
        require(opts.get("refs"), "Supply the address of a pull request, Jira item or GitHub issue.")
        fields["refs"] = status_updates.addresses(opts["refs"])
    return tool, fields


def issue_command(path: str, action: str, key: str | None, opts: dict, as_json: bool) -> int | None:
    """Run a command on a server if its issue or project is there. Return None for local work."""

    def work(desk: Desk) -> dict | None:
        if action == "plan":
            row = (
                desk.box.connection(opts["project"])
                if opts["project"]
                else desk.box.connection(desk.here())
            )
            if row is None:
                return None
            extra = [name for name in ("config", "team") if opts[name]]
            require(not extra, f"--{'/'.join(extra)} is not available for an issue on a server yet.")
            require(opts["title"], "Give the issue a title.")
            fields = dict(key=key, title=opts["title"])
            fields |= dict(description=opts["description"]) if opts["description"] else {}
            fields |= dict(refs=status_updates.addresses(opts["refs"])) if opts["refs"] else {}
            return desk.change(row, "create_issue", fields)
        if action == "list":
            names = opts["project"] or []
            row = next(filter(None, map(desk.box.connection, names)), None)
            if row is None:
                return None
            require(len(names) == 1, f"{row.project} is on a server. List it alone.")
            extra = [name for name in ("active", "user", "delivery", "sort") if opts[name]]
            require(not extra, f"--{'/'.join(extra)} is not available for a project on a server yet.")
            states = opts["status"] or []
            require(len(states) < 2, "Use one --status for a project on a server.")
            return desk.read(row, "find_issues", dict(status=states[0]) if states else {})
        row = desk.owner(key) if key else None
        if row is None:
            return None
        tool, fields = translate(action, key, opts)
        if tool == "send_update":
            fields |= dict(id=os.urandom(16).hex(), happened_at=status_updates.utc(time.time()))
        return desk.read(row, tool, fields) if tool in READS else desk.change(row, tool, fields)

    answer = with_desk(path, work)
    if answer is None:
        return None
    print(json.dumps(answer, ensure_ascii=False) if as_json else described(answer))
    return 0


def sender(desk: Desk, row: Connection) -> reporting.Send:
    """Send run reports over this computer's connection. Starts and ends wait here if they have to."""

    def send(tool: str, arguments: dict, *, keep: bool = False) -> None:
        desk.down.clear()  # The server may be back since the last report.
        if keep:
            desk.change(row, tool, arguments)
            return
        desk.flush(row)  # A start that is still waiting has to arrive first.
        desk._ask(row, tool, arguments, "alive")

    return send


def time_command(path: str, key: str, opts: dict, argv: list[str]) -> int | None:
    """Time a command for an issue on a server. Return None if the issue is on this computer."""
    if not exists(path):
        return None
    with closing(Outbox(path)) as box, closing(Desk(box, path)) as desk:
        row = desk.owner(key) if box.connections() else None
        if row is None:
            return None
        require(argv, "Supply a command after --")
        require(not opts.get("tasks"), "--task is not available for an issue on a server yet.")
        lane = os.environ.get("DAILIES_LANE") or "default"
        require(opts.get("lane") == lane, "--lane is not available for an issue on a server yet.")
        return reporting.wrap(argv, sender(desk, row), opts["name"], about=dict(issue=key))


def direct(line: Line, project: str, about: dict | None = None) -> reporting.Send:
    """Send run reports with a key alone, as a CI job does. Nothing is kept if they cannot be sent."""

    def send(tool: str, arguments: dict, *, keep: bool = False) -> dict:
        body = dict(id=os.urandom(16).hex(), project=project, tool=tool, arguments=arguments)
        if tool != "run_heartbeat":
            body["from"] = came_from(".", (about or {}) | arguments)
        return line.ask("POST", body)

    return send


def report(path: str, opts: dict, as_json: bool) -> int:
    """Report a result, or run a command and report it while it runs."""
    project = opts.get("project") or os.environ.get("DAILIES_PROJECT")
    require(project, "Name the project with --project or DAILIES_PROJECT.")
    argv, result = opts.get("argv") or [], opts.get("result")
    require(bool(argv) != bool(result), "Give --result, or a command after --.")
    address = opts.get("server") or os.environ.get("DAILIES_SERVER")

    def work(send: reporting.Send) -> int:
        if argv:
            name = opts.get("name") or Path(argv[0]).name
            about = {key: opts[key] for key in ("issue", "branch") if opts.get(key)}
            return reporting.wrap(argv, send, name, run=opts.get("id") or "", about=about)
        require(opts.get("id"), "Give --id, such as the CI run's number and attempt.")
        fields = dict(source_id=opts["id"], result=result)
        fields |= {key: opts[key] for key in ("name", "issue", "commit", "link", "branch") if opts.get(key)}
        answer = send("ci_result", fields)
        print(json.dumps(answer) if as_json else f"Reported {result} to {project}.")
        return 0

    if address:
        secret = (
            server_wire.read_key_file(opts["key_file"])
            if opts.get("key_file")
            else os.environ.get("DAILIES_KEY", "").strip()
        )
        require(secret, "Put the key in DAILIES_KEY, or name a private file with --key-file.")
        certificate = opts.get("certificate") or ""
        with closing(Line(server_wire.checked_url(address), secret, certificate)) as line:
            return work(direct(line, project, opts))
    require(exists(path), "Name the server with --server or DAILIES_SERVER.")
    with closing(Outbox(path)) as box, closing(Desk(box, path)) as desk:
        row = box.connection(project)
        require(row, f"{project} is not connected here. Name the server with --server.")
        desk.about = {"branch": opts.get("branch")}
        return work(sender(desk, row) if argv else direct(desk.line(row), project, opts))


def described(answer: dict) -> str:
    """Return a short text for people."""
    server = answer["server"]
    lines = []
    if "issues" in answer:
        lines = [f"{row['key']} · {row['title']} · {row['status']}" for row in answer["issues"]]
        lines = lines or [f"{server['project']} has no issues."]
        if "next_offset" in answer:
            lines.append(f"Showing {len(answer['issues'])} of {answer['total']}.")
    elif "task_list" in answer:
        lines = [f"{answer['key']} · {answer['title']} · {answer['status']}"]
        given = {each["task"]: each for each in answer.get("answers", [])}
        for task in answer["task_list"]:
            lines.append(f"  {task['id']}. {task['name']} · {task['status']}")
            if found := given.get(task["id"]):
                lines.append(f"    {found['by']} answered: {found['text']}")
        if "next_task_offset" in answer:
            lines.append("  More tasks are on the server.")
    elif not server["sent"]:
        lines = [f"Saved here for {server['project']}. {server['reason']} {server['waiting']} waiting."]
    else:
        tasks = answer.get("tasks") if isinstance(answer.get("tasks"), list) else []
        task = answer.get("task") or {}
        parts = [answer["result"].capitalize(), answer["issue"]]
        parts += [f"{each['id']}. {each['name']}" for each in tasks]
        parts += [f"{task['id']}. {task['name']} · {task['status']}"] if task else []
        lines = [" · ".join([*parts, f"{server['project']} on the server"])]
    if "time" in server:
        lines.append(server["time"])
    if "copy_from" in server:
        lines.append(f"Saved copy from {server['copy_from']}. {server['reason']}")
    return "\n".join(lines)


def names(path: str) -> list[str]:
    if not exists(path):
        return []
    with closing(Outbox(path)) as box:
        return [row.project for row in box.connections()]


def posted(path: str, document: object) -> dict | None:
    """Send one shared-format update to a server if its issue is there."""
    if not isinstance(document, dict) or not isinstance(document.get("issue_key"), str):
        return None
    fields = {name: value for name, value in document.items() if name not in ("version", "observed_at")}
    answer = with_desk(path, lambda desk: desk.tool("send_update", fields))
    if answer is None:
        return None
    found = dict(id=document.get("id"), project=answer["server"]["project"], issue=document["issue_key"])
    return found | answer


# The Git hook


def repository_project(path: str, remote: str) -> str | None:
    if not exists(path):
        return None
    with closing(Outbox(path)) as box:
        row = box.connection(box.repository_project(remote))
        return row.project if row else None


def commits(path: str, remote: str, sent: list[dict], root: str = ".") -> list[dict] | None:
    """Save reported commits for the server that this repository belongs to."""

    def work(desk: Desk) -> dict | None:
        row = desk.box.connection(desk.box.repository_project(remote))
        if row is None:
            return None
        rows = []
        for fields in sent:
            if not row.titles:
                fields = {
                    name: value for name, value in fields.items() if name not in ("subject", "branch")
                }
            origin = came_from(root, {}, "hook")
            origin["commit"] = fields["commit"]
            # The branch is part of what stays here unless this connection sends titles.
            origin.pop("branch", None)
            if _sendable("branch", fields.get("branch")):
                origin["branch"] = fields["branch"]
            answer = desk.change(
                row, "record_commit", dict(fields, repository=remote), watched=False, origin=origin
            )
            rows.append(dict(dict(project=row.project, issue=None, reason=""), **answer))
        return dict(rows=rows)

    found = with_desk(path, work)
    return found["rows"] if found else None


# dailies server


def arguments(sub, clean) -> None:
    label = "Connect projects on a shared server and see what still has to be sent"
    parser = sub.add_parser("server", help=label, description=label + ".")
    todo = parser.add_subparsers(dest="operation", metavar="COMMAND", required=True)

    def command(name: str, text: str):
        a = todo.add_parser(name, help=text, description=text + ".")
        a.add_argument("--json", action="store_true")
        return a

    a = command("connect", "Use a project on a server from this computer")
    a.add_argument("url", type=clean, metavar="ADDRESS")
    a.add_argument("--project", required=True, metavar="NAME", type=clean)
    a.add_argument(
        "--key-file", metavar="FILE", type=clean, help="use a private key file, not the key store"
    )
    a.add_argument("--certificate", metavar="FILE", type=clean, help="trust this certificate")
    a.add_argument("--no-repository", action="store_true", help="do not link the current repository")
    a.add_argument("--timeout", type=int, default=5, metavar="SECONDS", help="1 to 60 (default: 5)")
    a.add_argument(
        "--commit-titles", action="store_true", help="also send each commit's first line and branch"
    )
    a.add_argument("--no-copies", action="store_true", help="save no copies for reading offline")
    a.add_argument("--most", type=int, default=10_000, metavar="N", help="unsent changes to keep at most")
    command("status", "Show connections, waiting changes and refused changes")
    a = command("report", "Report a result, or a command while it runs. Append -- and the command")
    a.add_argument("--project", type=clean, metavar="NAME", help="or set DAILIES_PROJECT")
    a.add_argument(
        "--server", type=clean, metavar="ADDRESS", help="or set DAILIES_SERVER, with DAILIES_KEY"
    )
    a.add_argument(
        "--key-file", metavar="FILE", type=clean, help="a private key file, instead of DAILIES_KEY"
    )
    a.add_argument("--certificate", metavar="FILE", type=clean, help="trust this certificate")
    a.add_argument("--id", type=clean, help="the run's own ID, such as a CI run's number and attempt")
    a.add_argument("--result", choices=["passed", "failed", "cancelled", "unknown"])
    a.add_argument("--name", type=clean, help="what ran, in a few words")
    a.add_argument("--issue", type=clean, metavar="KEY")
    a.add_argument("--commit", type=clean, help="the commit that was tested")
    a.add_argument("--link", type=clean, help="an https address of the run")
    a.add_argument("--branch", type=clean)
    command("send", "Send waiting changes now")
    command("retry", "Send a refused change again").add_argument("number", type=int)
    command("drop", "Drop a refused change for good").add_argument("number", type=int)
    a = command("disconnect", "Stop using a server project from this computer")
    a.add_argument("project", type=clean)
    a.add_argument("--drop-unsent", action="store_true", help="also drop changes that were not sent")


def ask_key() -> str:
    if sys.stdin.isatty():
        return getpass.getpass("Assistant key (not shown): ").strip()
    return sys.stdin.readline(1024).strip()


def check_local(path: str, project: dict) -> list[str]:
    """Refuse a project that this computer keeps or syncs itself. Return its linked repositories."""
    if not Path(path).expanduser().is_file():
        return []
    store = Store(path, existing=True, existing_timeout=8)
    store.origin = "CLI"
    with closing(store.db) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not projects.available(db):
            known = None
        else:
            known = db.execute(
                "SELECT id FROM project_registry WHERE name=? COLLATE NOCASE", (project["name"],)
            ).fetchone()
        mine = (
            known
            or db.execute(
                "SELECT 1 FROM summaries WHERE project=? COLLATE NOCASE", (project["name"],)
            ).fetchone()
        )
        if not mine:
            return []
        require(
            known and known[0] == project["id"],
            f"This computer has its own project named {project['name']}. Move it to the server first,"
            " or rename one of them.",
        )
        syncing = sync_publish.available(db) and db.execute(
            "SELECT 1 FROM sync_projects WHERE project=?", known
        )
        require(
            not (syncing and syncing.fetchone()),
            f"{project['name']} syncs through a folder. Run dailies sync off first, then sync once more.",
        )
        server_link.mark(db, known[0], store.clock(), store.origin)
        rows = db.execute("SELECT remote FROM project_repositories WHERE project=?", known)
        return [remote for (remote,) in rows]


def connect(path: str, opts: dict) -> dict:
    require(not vault.selected(path), "A protected workspace cannot connect to a server.")
    require(1 <= opts["timeout"] <= 60, "Use 1 to 60 seconds.")
    require(1 <= opts["most"] <= 1_000_000, "Use 1 to 1000000 for --most.")
    url = server_wire.checked_url(opts["url"])
    files = [
        str(Path(opts[name]).expanduser().resolve()) if opts[name] else ""
        for name in ("certificate", "key_file")
    ]
    secret = server_wire.read_key_file(files[1]) if files[1] else ask_key()
    require(secret, "Paste the key that you made on the server's Keys page.")
    with closing(Line(url, secret, files[0], opts["timeout"])) as line:
        offered = line.ask("GET")["projects"]
    names = {row["name"].casefold(): row for row in offered}
    found = names.get(opts["project"].casefold())
    if not found or "read" not in found["can"]:
        raise Error(f"This key cannot open {opts['project']}. Check the name and the key's projects.")
    try:
        here, missing = projects.origin("."), ""
    except Error as error:
        here, missing = None, str(error)
    if missing and not opts["no_repository"]:
        require(renewing(path, url, found), unusable(missing, found["name"]))
    linked = check_local(path, found)
    remote = None if opts["no_repository"] else here
    with closing(Outbox(path, create=True)) as box:
        old = box.connection(found["name"])
        require(
            not old
            or (old.url, old.uid) == (url, found["id"])
            or not (box.next(old.project) or box.changes(old.project, refused=True)),
            f"{found['name']} still has unsent or refused changes for {old and old.url}."
            " Send or drop them first.",
        )
        if not files[1]:
            server_wire.save_key(url, found["id"], secret)
        row = Connection(
            found["name"],
            found["id"],
            url,
            *files,
            opts["timeout"],
            not opts["no_copies"],
            opts["most"],
            opts["commit_titles"],
            time.time(),
            time.time(),
        )
        box.connect(row)
        for each in filter(None, [*linked, remote]):
            box.link(each, row.project)
        repositories = box.repositories(row.project)
    return dict(
        project=row.project,
        server=url,
        can=found["can"],
        repositories=repositories,
        linked_here=here in repositories,
    )


def renewing(path: str, url: str, project: dict) -> bool:
    """Say whether this computer already uses this project, so connecting only replaces its key."""
    if not exists(path):
        return False
    with closing(Outbox(path)) as box:
        old = box.connection(project["name"])
        return bool(old) and (old.url, old.uid) == (url, project["id"])


def unusable(reason: str, project: str) -> str:
    """Explain why commands in this directory would not use the server, and what to do."""
    return (
        f"{reason} A new issue or commit from here would stay on this computer, so nothing was connected."
        " Run this again inside a clone of the project that has an origin remote, or add one with"
        " git remote add origin URL. To connect without a repository, add --no-repository and start"
        f" issues with {plan_for(project)}."
    )


def plan_for(project: str) -> str:
    return f'dailies plan KEY "Title" --project {shlex.quote(project)}'


def connected_text(result: dict) -> str:
    text = f"Connected {result['project']}."
    if result["linked_here"]:
        text += " Commands, hooks and assistants on this computer now use the server."
    else:
        text += (
            " This folder is not linked to it, so a new issue or commit from here stays on this computer."
            f" To start an issue on the server, run {plan_for(result['project'])}."
        )
    return text + "".join(f"\nRepository {remote}" for remote in result["repositories"])


def status(box: Outbox) -> list[dict]:
    rows = []
    for row in box.connections():
        waiting, refused = (box.changes(row.project, refused=value) for value in (False, True))
        rows.append(
            dict(
                project=row.project,
                server=row.url,
                last_reached=status_updates.utc(row.reached) if row.reached else None,
                trouble=row.trouble or None,
                waiting=len(waiting),
                oldest=status_updates.utc(waiting[0].at) if waiting else None,
                refused=[
                    dict(number=each.number, change=each.tool, about=about(each), reason=each.refused)
                    for each in refused
                ],
                repositories=box.repositories(row.project),
            )
        )
    return rows


def about(change: Change) -> str:
    fields = change.arguments
    named = fields.get("issue") or fields.get("issue_key") or fields.get("key") or fields.get("commit", "")
    what = [fields.get("action"), fields.get("task"), *fields.get("tasks", []), fields.get("title")]
    what += fields.get("refs", [])
    return " · ".join([named[:200], *(str(each)[:200] for each in what if each)])


def show_status(rows: list[dict]) -> None:
    for row in rows:
        print(
            f"{row['project']} · {row['server']} · {row['waiting']} waiting · {len(row['refused'])} refused"
        )
        if row["trouble"]:
            print(f"  {row['trouble']}")
        for each in row["refused"]:
            print(f"  {each['number']}. {each['about']} · {each['reason']}")
        if row["refused"]:
            print(
                "  Send one again with dailies server retry NUMBER, or drop it with dailies server drop NUMBER."
            )


def send(box: Outbox, path: str) -> bool:
    clear = True
    with closing(Desk(box, path)) as desk:
        for row in box.connections():
            try:
                desk.flush(row)
            except (Unreachable, BadKey):
                clear = False
        if desk.untimed:
            print(answer_note("", sent=True, untimed=desk.untimed)["time"], file=sys.stderr)
    return clear


def disconnect(box: Outbox, project: str, drop: bool) -> dict:
    row = box.connection(project)
    if row is None:
        raise Error(f"{project} is not connected.")
    unsent = [*box.changes(row.project, refused=False), *box.changes(row.project, refused=True)]
    require(
        drop or not unsent,
        f"{len(unsent)} changes were not sent. Send them first, or add --drop-unsent to lose them.",
    )
    if not row.key_file:
        server_wire.forget_key(row.url, row.uid)
    box.disconnect(row.project)
    return dict(disconnected=row.project, dropped=len(unsent))


def command(path: str, opts: dict, as_json: bool) -> int:
    operation = opts["operation"]
    if operation == "report":
        return report(path, opts, as_json)
    if operation == "connect":
        result = connect(path, opts)
        print(json.dumps(result) if as_json else connected_text(result))
        return 0
    if operation == "status" and not exists(path):
        print("[]" if as_json else "This computer is not connected to a server.")
        return 0
    with closing(Outbox(path)) as box:
        if operation == "disconnect":
            result = disconnect(box, opts["project"], opts["drop_unsent"])
            print(json.dumps(result) if as_json else f"Disconnected {result['disconnected']}.")
            return 0
        code = 0
        if operation in ("retry", "drop"):
            box.settle(opts["number"], again=operation == "retry")
        if operation in ("send", "retry"):
            code = 0 if send(box, path) else 1
        rows = status(box)
        if as_json:
            print(json.dumps(rows, ensure_ascii=False))
        else:
            show_status(rows)
        return code or int(operation == "send" and any(row["refused"] for row in rows))
