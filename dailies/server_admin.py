"""The commands that manage a Dailies server's people, roles, keys and activity log on the server itself."""

import getpass
import json
import os
import time
from contextlib import closing
from pathlib import Path

from . import projects, server_access, vault
from .display import clock
from .storage import Store
from .tracker import require

SETUP = "Create a project first: dailies plan KEY TITLE --project NAME."


def arguments(sub, clean) -> None:
    label = "Manage who can use a Dailies server, on the server itself"
    parser = sub.add_parser("server", help=label, description=label)
    commands = parser.add_subparsers(dest="operation", required=True)

    def add(name, text):
        command = commands.add_parser(name, help=text, description=text)
        command.add_argument("--json", action="store_true")
        return command

    add("people", "List people, their projects and roles")
    command = add("add-person", "Add someone. They see nothing until you give them a project")
    command.add_argument("name", type=clean)
    command.add_argument("--owner", action="store_true", help="may manage the whole server")
    command = add("remove-person", "Take away someone's access and cancel their keys")
    command.add_argument("name", type=clean)
    command = add("owner", "Choose whether someone may manage the whole server")
    command.add_argument("name", type=clean)
    command.add_argument("state", choices=("on", "off"))
    command = add("role", "Give someone a role on one project, or none")
    command.add_argument("name", type=clean)
    command.add_argument("project", type=clean)
    command.add_argument("role", choices=(*server_access.ROLES, "none"))
    add("keys", "List keys for assistants and tools")
    command = add("add-key", "Make a key for one assistant or tool. It is shown once")
    command.add_argument("name", type=clean, help='such as "Claude Code on my laptop"')
    command.add_argument(
        "--for",
        dest="holder",
        type=clean,
        metavar="PERSON",
        required=True,
        help="whose access the key borrows",
    )
    command.add_argument("--project", dest="projects", type=clean, action="append", required=True)
    command.add_argument("--read-only", action="store_true", help="the key cannot change anything")
    command.add_argument("--days", type=int, default=90, help="until it expires (default: 90)")
    command = add("cancel-key", "Stop a key from working")
    command.add_argument("id", type=clean)
    command = add("log", "Show who signed in, what changed and what was refused, newest first")
    command.add_argument("--before", type=int, metavar="NUMBER", help="continue from an earlier page")
    command.add_argument("--limit", type=int, default=server_access.PAGE)
    command.add_argument("--check", action="store_true", help="check that no entry was changed")


def command(path: str, opts: dict, as_json: bool) -> int:
    operation = opts["operation"]
    require(path != ":memory:", "A server needs a saved database. Check dailies info.")
    require(not vault.selected(path), "Server access is not available for protected workspaces yet.")
    require(
        not os.environ.get("DAILIES_SESSION"),
        "Manage server access outside a launched assistant session.",
    )
    database = str(Path(path).expanduser())
    records = server_access.location(database)
    now = time.time()
    by = f"{os.environ.get('DAILIES_USER') or getpass.getuser()} (on the server)"
    with closing(server_access.connect(records, create=bool(opts.get("owner")))) as db:
        if operation in ("role", "add-key"):
            result, lines = with_projects(db, database, operation, opts, by, now)
        elif operation in ("people", "keys"):
            result, lines = listing(db, database, operation, now)
        elif operation == "log":
            result, lines = activity(db, database, opts)
        else:
            result, lines = change(db, operation, opts, by, now)
    print(json.dumps(result, ensure_ascii=False) if as_json else "\n".join(lines))
    return int(operation == "log" and opts["check"] and not result["ok"])


def with_projects(db, database: str, operation: str, opts: dict, by: str, now: float):
    """Turn project names into permanent IDs, so renaming a project never moves someone's access."""
    require(Path(database).exists(), SETUP)
    store = Store(database, existing=True, existing_timeout=8)
    store.origin = "CLI"
    with closing(store.db), store.db:
        store.db.execute("BEGIN IMMEDIATE")
        ids = {}
        for name in opts["projects"] if operation == "add-key" else [opts["project"]]:
            projects.find(store.db, name)
            ids[name] = projects.register(store.db, name, now, by, store.origin)
    if operation == "role":
        role = None if opts["role"] == "none" else opts["role"]
        project = opts["project"]
        result = server_access.set_role(db, opts["name"], ids[project], role, by, now)
        result["project"] = project
        text = f"{role} on {project}" if role else f"no access to {project}"
        lines = [f"{result['person']} · {text}{'' if result['changed'] else ' · already set'}"]
        return result, lines
    result = server_access.add_key(
        db, opts["holder"], opts["name"], list(ids.values()), not opts["read_only"], opts["days"], by, now
    )
    result["projects"] = sorted(ids)
    lines = [
        f"{result['name']} · for {result['person']} · {', '.join(result['projects'])}"
        f" · expires {clock(result['expires'], '%Y-%m-%d')}",
        result["key"],
        "Copy the key now. It is not saved and cannot be shown again.",
    ]
    return result, lines


def change(db, operation: str, opts: dict, by: str, now: float):
    if operation == "add-person":
        uid = server_access.add_person(db, opts["name"], opts["owner"], by, now)
        hint = "may manage the whole server" if opts["owner"] else "sees nothing until you give them a role"
        return dict(id=uid, person=opts["name"], owner=opts["owner"]), [f"{opts['name']} · added · {hint}"]
    if operation == "remove-person":
        result = server_access.remove_person(db, opts["name"], by, now)
        return result, [
            f"{result['person']} · removed · projects: {result['projects']}, keys canceled: {result['keys']}"
        ]
    if operation == "owner":
        result = server_access.set_owner(db, opts["name"], opts["state"] == "on", by, now)
        state = "owner" if result["owner"] else "not an owner"
        return result, [f"{result['person']} · {state}{'' if result['changed'] else ' · already set'}"]
    result = server_access.cancel_key(db, opts["id"], by, now)
    return result, [
        f"{result['name']} · for {result['person']} · {'canceled' if result['changed'] else 'already canceled'}"
    ]


def names(database: str) -> dict[str, str]:
    """Map permanent project IDs to today's names. The records keep IDs only."""
    if not Path(database).exists():
        return {}
    store = Store(database, read_only=True)
    with closing(store.db):
        if not projects.available(store.db):
            return {}
        return dict(store.db.execute("SELECT id,name FROM project_registry"))


def listing(db, database: str, operation: str, now: float):
    known = names(database)
    if operation == "people":
        rows = server_access.people(db)
        lines = []
        for row in rows:
            for item in row["projects"]:
                item["project"] = known.get(item["id"], item["id"])
            row["projects"].sort(key=lambda item: item["project"].casefold())
            roles = ["owner, all projects"] if row["owner"] else []
            roles += [f"{item['project']}: {item['role']}" for item in row["projects"]]
            lines.append(" · ".join((row["name"], *(roles or ["no projects yet"]))))
        return rows, lines or [server_access.START]
    rows = server_access.keys(db, now)
    lines = []
    for row in rows:
        row["projects"] = sorted(known.get(uid, uid) for uid in row["projects"])
        state = "expired" if row["expired"] else "expires " + clock(row["expires"], "%Y-%m-%d")
        rights = "read and change" if row["change"] else "read only"
        used = "last used " + clock(row["used"], "%Y-%m-%d %H:%M") if row["used"] else "never used"
        lines.append(
            " · ".join(
                (row["id"], row["name"], row["person"], ", ".join(row["projects"]), rights, state, used)
            )
        )
    return rows, lines or ["No keys yet."]


def activity(db, database: str, opts: dict):
    if opts["check"]:
        result = server_access.check_log(db)
        if result["ok"]:
            lines = [f"No entry was changed · {result['entries']:,} checked", f"Code  {result['code']}"]
        else:
            lines = [
                f"Entry {result['problem']:,} was changed or is missing. Keep a copy of the file and ask why."
            ]
        return result, lines
    require(1 <= opts["limit"] <= 1000, "Choose 1 to 1,000 entries.")
    known = names(database)
    rows = server_access.entries(db, opts["before"], opts["limit"])
    lines = []
    for row in rows:
        ids = row.get("projects") or [row[field] for field in ("project",) if field in row]
        places = ", ".join(known.get(uid, uid) for uid in ids)
        detail = (
            row.get("person"),
            places,
            row.get("role"),
            row.get("key"),
            row.get("action"),
            row.get("reason"),
        )
        parts = (str(row["seq"]), clock(row["at"], "%Y-%m-%d %H:%M"), row["who"], row["event"], *detail)
        lines.append(" · ".join(filter(None, parts)))
    if len(rows) == opts["limit"] and rows[-1]["seq"] > 1:
        lines.append(f"Older entries: dailies server log --before {rows[-1]['seq']}")
    return rows, lines
