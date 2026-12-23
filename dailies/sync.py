"""Team sync through a shared folder: choose projects, send them, and keep copies of teammates' work."""

import getpass
import json
import os
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

from . import (
    privacy,
    projects,
    seen,
    server_link,
    sharing,
    sync_background,
    sync_publish,
    sync_receive,
    vault,
)
from .sources import age
from .storage import Store
from .sync_background import MIN_INTERVAL
from .sync_format import MAX_NAME, name, new_id
from .tracker import Error, require

SETUP = 'Choose a shared folder first: dailies sync folder DIR --as "Your name".'
# Commands that can read a teammate's copy. Each one is read-only for its whole run.
READS = frozenset(
    "now list show attention timeline today activity delivery sessions prs users search decision thread "
    "milestones project sources".split()
)
READ_ONLY = (
    "A teammate's work is read-only. Use --person with a command that reads, such as now, list or show."
)


def arguments(sub, clean) -> None:
    label = "Share chosen projects with teammates through a synced folder"
    parser = sub.add_parser("sync", help=label, description=label)
    commands = parser.add_subparsers(dest="operation", required=True)
    for operation, text in (
        ("status", "Show what syncs, when it last worked and whose work you have"),
        ("folder", "Choose the shared folder and the name teammates see"),
        ("on", "Sync everything written in a project"),
        ("off", "Stop syncing a project and take it out of the folder"),
        ("run", "Send your projects and read your teammates' work"),
        ("start", "Keep syncing in the background, without an open terminal"),
        ("stop", "Stop syncing in the background"),
        ("restart", "Send everything again after a restore, as the only copy of this database"),
    ):
        command = commands.add_parser(operation, help=text, description=text)
        if operation == "folder":
            command.add_argument("folder", type=clean, metavar="DIR")
            command.add_argument("--as", dest="name", type=clean, required=True, help="your name")
        if operation in ("on", "off"):
            command.add_argument("project", type=clean)
        if operation == "run":
            command.add_argument(
                "--follow", action="store_true", help="keep syncing until you press Ctrl+C"
            )
        if operation in ("run", "start"):
            text = (
                "with --follow (default: 60)" if operation == "run" else "between two syncs (default: 60)"
            )
            command.add_argument("--interval", type=int, default=60, metavar="SECONDS", help=text)
        command.add_argument("--json", action="store_true")


def plural(count: int, noun: str) -> str:
    many = noun[:-1] + "ies" if noun.endswith("y") else noun + "s"
    return f"{count:,} {noun if count == 1 else many}"


def choose_folder(store, database: str, folder: str, person: str) -> dict:
    path = Path(folder).expanduser().absolute()
    require(path.is_dir(), "Choose an existing folder.")
    require(name(person), f"Use a name of up to {MAX_NAME} characters.")
    privacy.screen(person, "sync name")
    sync_publish.outside_shared(
        Path(database), path, "Keep the Dailies database outside the shared folder."
    )
    db = store.db
    with db:
        db.execute("BEGIN IMMEDIATE")
        sync_publish.ensure_tables(db)
        projects.ensure_tables(db)
        settings = sync_publish.state(db)
        fields = dict(folder=str(path), name=person)
        if "epoch" not in settings:
            fields.update(epoch=new_id(), revision=0)
        elif settings["folder"] != str(path):
            # The old result says nothing about the new folder.
            fields.update(manifest=None, checked=None, error=None)
        sync_publish.save(db, **fields)
    return dict(result="saved", folder=str(path), name=person)


def switch(store, project: str, on: bool, actor: str) -> dict:
    """Choose whether a whole project syncs. Repeating the choice changes nothing."""
    db = store.db
    with db:
        db.execute("BEGIN IMMEDIATE")
        require("folder" in sync_publish.state(db), SETUP)
        row = projects.find(db, project)
        uid = projects.register(db, project, store.clock(), actor, store.origin)
        if on:
            server_link.refuse_moved(db, uid, project)
            changed = db.execute(
                "INSERT OR IGNORE INTO sync_projects(project,since,actor) VALUES (?,?,?)",
                (uid, store.clock(), actor),
            ).rowcount
        else:
            changed = db.execute("DELETE FROM sync_projects WHERE project=?", (uid,)).rowcount
        if changed:
            # Issues in other synced projects can refer to this one, so everything is written again.
            sync_publish.save(db, fresh=True)
    result = ("on" if on else "off") if changed else f"already {'on' if on else 'off'}"
    return dict(
        result=result, project=project, id=uid, issues=row["issues"], repositories=len(row["repos"])
    )


def exchange(store, database: str) -> dict:
    """Send, then receive. A problem on one side never stops the other."""
    settings = sync_publish.state(store.db)
    require("folder" in settings, SETUP)
    try:
        sent = dict(sync_publish.publish(store, database), error=None)
    except (Error, OSError) as error:
        text = str(error) if isinstance(error, Error) else sync_publish.UNAVAILABLE
        sent = dict(result="not sent", files=0, held=[], error=text)
    with store.db:
        sync_publish.save(store.db, error=sent["error"])
    source = store.db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
    try:
        received = sync_receive.receive_all(database, settings["folder"], source, store.clock())
    except (Error, OSError):
        received = []
    return dict(schema="dailies.sync-run.v1", at=store.clock(), sent=sent, received=received)


def report(store, database: str) -> dict:
    db = store.db
    settings = sync_publish.state(db)
    chosen = {}
    held = []
    if settings:
        chosen = dict(db.execute("SELECT project,since FROM sync_projects"))
        held = [key for (key,) in db.execute("SELECT feature FROM sync_held ORDER BY feature")]
    people = [
        dict(
            id=row["id"],
            name=row["name"],
            last_update=row["at"],
            old=store.clock() - row["at"] > sync_receive.OLD,
            projects=row["projects"],
            missing_files=row["waiting"] + len(row["damaged"]),
            unreadable=row["unreadable"],
        )
        for row in sync_receive.people(database)
    ]
    return dict(
        schema="dailies.sync.v1",
        at=store.clock(),
        folder=settings.get("folder"),
        name=settings.get("name"),
        last_success=settings.get("checked"),
        error=settings.get("error"),
        background=sync_background.describe(database),
        paused=bool(sharing.state(db)[0]),
        projects=[
            dict(id=row["id"], project=row["project"], issues=row["issues"], sync=row["id"] in chosen)
            for row in projects.listing(db)
        ],
        held=held,
        people=people,
    )


def held_text(keys: list[str]) -> str:
    named = ", ".join(keys[:5]) + (f" and {len(keys) - 5} more" if len(keys) > 5 else "")
    return f"Not sent, may contain a password or key: {named}. Withdraw that text and sync again."


def describe_run(result: dict) -> list[str]:
    sent = result["sent"]
    rows = [f"Not sent · {sent['error']}"] if sent["error"] else []
    if sent["files"]:
        rows.append("Sent your latest work")
    if sent["held"]:
        rows.append(held_text(sent["held"]))
    for person in result["received"]:
        if person["result"] != "nothing new" or person["reason"]:
            who = person["name"] or f"Someone new ({person['id'][:8]})"
            rows.append(" · ".join(filter(None, (who, person["result"], person["reason"]))))
    return rows


def describe_status(result: dict) -> list[str]:
    now = result["at"]
    if not result["folder"]:
        return ["Sync is off. Everything stays on this computer.", SETUP]
    rows = [f"Folder  {result['folder']}", f"You are  {result['name']}"]
    last = result["last_success"]
    rows.append("Last synced  " + (age(now - last) if last else "not yet. Run dailies sync run."))
    background = result["background"]
    if background["running"] and background["wanted"]:
        rows.append(f"Background  running, every {background['interval']} seconds")
    elif background["wanted"]:
        rows.append("Background  not running. Start it with dailies sync start.")
    else:
        rows.append("Background  off. Start it with dailies sync start.")
    if result["error"]:
        rows.append("Problem  " + result["error"])
    if result["paused"]:
        rows.append("Paused  Sending is paused. Check dailies sharing status.")
    chosen = [row for row in result["projects"] if row["sync"]]
    local = len(result["projects"]) - len(chosen)
    rows.append("Your projects")
    rows += [f"  {row['project']} · {plural(row['issues'], 'issue')} · syncing" for row in chosen]
    rows.append(f"  {plural(local, 'project')} only on this computer")
    if result["held"]:
        rows.append(held_text(result["held"]))
    rows.append("Teammates")
    for person in result["people"]:
        parts = [person["name"], "last update " + age(now - person["last_update"])]
        parts += [f"{row['project']} ({plural(row['issues'], 'issue')})" for row in person["projects"]]
        if person["missing_files"]:
            parts.append(f"{plural(person['missing_files'], 'file')} missing")
        if person["unreadable"]:
            parts.append(f"{plural(len(person['unreadable']), 'issue')} could not be read")
        rows.append("  " + " · ".join(parts))
    if not result["people"]:
        rows.append("  Nobody else yet")
    return rows


def failed(result: dict) -> bool:
    return bool(result["sent"]["error"]) or any(row["result"] == "skipped" for row in result["received"])


def run(path: str) -> dict:
    """Sync once. The lock keeps a second sync, or a changed choice, from interleaving."""
    store = Store(path, existing=True, existing_timeout=8)
    with closing(store.db), seen.locked_folder(sync_receive.root(path)):
        return exchange(store, path)


def follow(path: str, interval: int, as_json: bool) -> None:
    """Repeat until interrupted. Say something only when something happened."""
    previous = None
    while True:
        try:
            result = run(path)
            rows = describe_run(result)
            text = json.dumps(result, ensure_ascii=False) if as_json and rows else "\n".join(rows)
        except (Error, OSError, sqlite3.Error) as error:
            text = json.dumps(dict(error=str(error))) if as_json else f"Not synced · {error}"
        # A problem that stays the same is reported once.
        if text and (text != previous or "Sent your" in text):
            print(text, flush=True)
        previous = text
        time.sleep(interval)


def reading(path: str, person: str, now: float) -> str:
    """Return the database to read for a teammate, and say on the error stream how old it is."""
    row = sync_receive.find(path, person)
    late = " · may have stopped syncing" if now - row["at"] > sync_receive.OLD else ""
    print(f"{row['name']} · last update {age(now - row['at'])}{late}", file=sys.stderr)
    return str(sync_receive.root(path) / f"{row['id']}.db")


def command(path: str, opts: dict, as_json: bool) -> int:
    operation = opts["operation"]
    require(path != ":memory:", "Sync needs a saved database. Check dailies info.")
    require(not vault.selected(path), "Sync is not available for protected workspaces.")
    require(
        operation == "status" or not os.environ.get("DAILIES_SESSION"),
        "Change what syncs outside a launched assistant session.",
    )
    database = str(Path(path).expanduser().absolute())
    actor = os.environ.get("DAILIES_USER") or getpass.getuser()
    # Somebody who only reads teammates' work can start without any project.
    if operation != "folder":
        require(Path(database).exists(), SETUP)
    if operation in ("run", "start"):
        require(opts["interval"] >= MIN_INTERVAL, f"Use an interval of at least {MIN_INTERVAL} seconds.")
    if operation == "run":
        if opts["follow"]:
            follow(database, opts["interval"], as_json)
        result = run(database)
        lines = describe_run(result) or ["Nothing new"]
        code = int(failed(result))
    elif operation in ("start", "stop"):
        result, lines = switch_background(database, operation, opts)
        code = 0
    elif operation == "status":
        store = Store(database, read_only=True)
        with closing(store.db) as db:
            db.execute("BEGIN")
            result = report(store, database)
        lines, code = describe_status(result), 0
    else:
        store = Store(database)
        store.origin = "CLI"
        with closing(store.db), seen.locked_folder(sync_receive.root(database)):
            result, lines, code = change(store, database, operation, opts, actor)
    print(json.dumps(result, ensure_ascii=False) if as_json else "\n".join(lines))
    return code


def switch_background(database: str, operation: str, opts: dict) -> tuple[dict, list[str]]:
    if operation == "stop":
        result = dict(result=sync_background.stop(database))
        return result, [f"Background sync {result['result']}. Your choices and copies stay as they are."]
    store = Store(database, read_only=True)
    with closing(store.db):
        require("folder" in sync_publish.state(store.db), SETUP)
    result = dict(result=sync_background.start(database, opts["interval"]), interval=opts["interval"])
    return result, [
        f"Background sync {result['result']}, every {opts['interval']} seconds",
        "After a restart, it starts again with your next dailies command. Stop it with dailies sync stop.",
    ]


def change(store, database: str, operation: str, opts: dict, actor: str) -> tuple[dict, list[str], int]:
    if operation == "folder":
        result = choose_folder(store, database, opts["folder"], opts["name"])
        lines = [
            f"Folder saved · teammates see you as {result['name']}",
            "Nothing syncs until you choose a project: dailies sync on PROJECT",
        ]
        return result, lines, 0
    if operation == "restart":
        require("folder" in sync_publish.state(store.db), SETUP)
        sync_publish.restart(store, database)
        result = exchange(store, database)
        return result, describe_run(result), int(failed(result))
    result = switch(store, opts["project"], operation == "on", actor)
    title = result["project"]
    if operation == "on":
        lines = [
            f"{title} · sync {result['result']} · {plural(result['issues'], 'issue')}, "
            f"{plural(result['repositories'], 'linked repository')}",
            "Everything written in this project will sync, and anyone who can open the folder can read it.",
            "Send it now with dailies sync run.",
        ]
        return result, lines, 0
    sent = exchange(store, database)["sent"]
    result["error"] = sent["error"]
    lines = [f"{title} · sync {result['result']} · new work stays on this computer"]
    lines.append(
        f"Still in the folder until the next sync · {sent['error']}"
        if sent["error"]
        else "Removed from the folder"
    )
    return result, lines, int(bool(sent["error"]))
