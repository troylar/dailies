"""Personal view settings. The screen, command line and local API all change them here.

Settings belong to one person in one workspace. They are kept beside sidebar priorities, outside the
database, so changing one never adds to an issue's history and never syncs to a team.
"""

import hmac
import json
import os
import secrets
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from . import vault
from .publishing import write_snapshot
from .seen import folder, locked_folder
from .storage import Store
from .tracker import Error, require

SCHEMA = "dailies.settings.v1"
FILE = "settings.json"
TOKEN = "api-token"
MAX_HISTORY = 500  # Changes kept for each setting. The oldest are dropped first.
ROUTES = ("Screen", "CLI", "API")


@dataclass(frozen=True)
class Setting:
    label: str
    values: tuple[str, ...]  # The first value is the default.
    applies: str


SETTINGS = {
    "appearance": Setting(
        "Light or dark colors", ("system", "light", "dark"), "Every page of your web view"
    ),
    "issue-order": Setting(
        "Order of the issue list",
        ("recent", "roadmap", "priority", "start", "due", "oldest", "project"),
        "The issue list in your web view",
    ),
}


class Conflict(Error):
    """Somebody changed the setting first. Carries what it is now."""

    def __init__(self, message: str, current: dict):
        super().__init__(message)
        self.current = current


def location(path: str | Path, viewer: str) -> Path:
    """Return the private folder for one person in one workspace."""
    require(
        not vault.selected(path),
        "Settings are unavailable for protected workspaces. The browser keeps its own choice.",
    )
    path = Path(path).expanduser()
    require(path.is_file(), "Create an issue first. See dailies plan --help.")
    with closing(Store(path, read_only=True).db) as db:
        source = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
    return folder(path, source, viewer, area="settings")


def read(root: Path) -> list[dict]:
    """Return every recorded change, oldest first."""
    try:
        content = json.loads((root / FILE).read_text(encoding="utf-8"))
        entries = content["history"]
        valid = all(
            entry["name"] in SETTINGS
            and entry["value"] in SETTINGS[entry["name"]].values
            and type(entry["revision"]) is int
            for entry in entries
        )
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        raise Error(f"Cannot read your settings. Check {root / FILE}.") from exc
    require(valid, f"Unknown value in your settings. Check {root / FILE}.")
    return entries


def describe(entries: list[dict], name: str) -> dict:
    """Describe one setting. Revision 0 means that nobody has chosen a value yet."""
    setting = SETTINGS[name]
    last = next((entry for entry in reversed(entries) if entry["name"] == name), None)
    return dict(
        name=name,
        label=setting.label,
        value=last["value"] if last else setting.values[0],
        default=setting.values[0],
        values=list(setting.values),
        applies=setting.applies,
        revision=last["revision"] if last else 0,
    )


def known(name) -> str:
    require(
        isinstance(name, str) and name in SETTINGS, "Unknown setting. Choose " + ", ".join(SETTINGS) + "."
    )
    return name


def everything(root: Path) -> list[dict]:
    entries = read(root)
    return [describe(entries, name) for name in SETTINGS]


def current(root: Path) -> dict[str, dict]:
    """Return only what the web view needs on each refresh."""
    return {row["name"]: dict(value=row["value"], revision=row["revision"]) for row in everything(root)}


def history(root: Path, name: str) -> list[dict]:
    """List changes to one setting, newest first."""
    known(name)
    return [entry for entry in reversed(read(root)) if entry["name"] == name]


def change(
    root: Path,
    name,
    value=None,
    *,
    undo: bool = False,
    revision: int | None = None,
    preview: bool = False,
    route: str,
    actor: str,
) -> dict:
    """Set or undo one setting. Repeating a value does nothing. Repeating an undo needs a revision."""
    known(name)
    require(route in ROUTES, "Unknown route.")
    require(undo is (value is None), "Choose a value or undo, not both.")
    require(revision is None or (type(revision) is int and revision >= 0), "Use a revision of 0 or more.")
    allowed = SETTINGS[name].values
    require(undo or value in allowed, f"Unknown value for {name}. Choose " + ", ".join(allowed) + ".")
    if preview:
        return apply(read(root), name, value, undo, revision)[0]
    with locked_folder(root):
        entries = read(root)
        result, entry = apply(entries, name, value, undo, revision)
        if entry:
            entry.update(route=route, actor=actor, at=time.time())
            own = [row for row in entries if row["name"] == name]
            if len(own) >= MAX_HISTORY:
                entries.remove(own[0])
            body = dict(version=1, history=[*entries, entry])
            write_snapshot(root / FILE, json.dumps(body, ensure_ascii=False))
    return result


def apply(
    entries: list[dict], name: str, value, undo: bool, revision: int | None
) -> tuple[dict, dict | None]:
    """Return the outcome and the entry to add, if anything changes."""
    before = describe(entries, name)
    if undo:
        require(before["revision"], f"{name} has not been changed, so there is nothing to undo.")
        value = history_value(entries, name)
    elif before["revision"] and value == before["value"]:
        return dict(before, result="unchanged", previous=value), None
    if revision is not None and revision != before["revision"]:
        raise Conflict(f"{name} was changed to {before['value']} first. Check it and choose again.", before)
    entry = dict(
        revision=max((row["revision"] for row in entries), default=0) + 1,
        name=name,
        value=value,
        previous=before["value"],
    )
    if undo:
        entry["undoes"] = before["revision"]
    return dict(describe([*entries, entry], name), result="changed", previous=before["value"]), entry


def history_value(entries: list[dict], name: str) -> str:
    """Return the value from before the latest change."""
    return next(entry["previous"] for entry in reversed(entries) if entry["name"] == name)


def api_token(root: Path) -> str:
    """Return the token that lets local scripts use the API. Create it on first use."""
    with locked_folder(root):
        if token := saved_token(root):
            return token
        token = secrets.token_urlsafe(32)
        with os.fdopen(os.open(root / TOKEN, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
            stream.write(token)
        return token


def saved_token(root: Path) -> str | None:
    try:
        return (root / TOKEN).read_text(encoding="ascii") or None
    except FileNotFoundError:
        return None


def authorized(root: Path, header: str | None) -> bool:
    """Check a bearer token. Without a saved token, the API is off."""
    token = saved_token(root)
    supplied = (header or "").removeprefix("Bearer ").encode()
    return token is not None and hmac.compare_digest(supplied, token.encode())


def request(root: Path, payload, *, route: str, actor: str) -> dict:
    """Apply one JSON request from the screen or the API."""
    require(
        isinstance(payload, dict)
        and payload.keys() <= {"name", "value", "undo", "revision", "preview"}
        and all(type(payload.get(flag, False)) is bool for flag in ("undo", "preview"))
        and isinstance(payload.get("value", ""), str),
        "Send a name with a value or undo, and optionally revision and preview.",
    )
    require(
        not payload.get("undo") or type(payload.get("revision")) is int,
        "Send the current revision with undo, so a retry cannot undo twice.",
    )
    return change(root, payload.pop("name", None), route=route, actor=actor, **payload)


def arguments(sub, clean) -> None:
    label = "Show or change how your web view looks and sorts"
    parser = sub.add_parser("settings", help=label, description=label)
    parser.add_argument("name", nargs="?", type=clean, help="setting to show or change (default: all)")
    parser.add_argument("value", nargs="?", type=clean, help="new value")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--undo", action="store_true", help="return to the value before the last change")
    group.add_argument("--history", action="store_true", help="list changes, newest first")
    group.add_argument(
        "--api-token", action="store_true", help="turn on the local API and print its private token"
    )
    group.add_argument("--api-off", action="store_true", help="turn off the local API and delete its token")
    parser.add_argument("--preview", action="store_true", help="show the result without saving")
    parser.add_argument(
        "--revision", type=int, metavar="N", help="refuse if the setting changed since this revision"
    )
    parser.add_argument("--json", action="store_true")


def command(path, viewer: str, actor: str, opts: dict, as_json: bool) -> int:
    name, value = opts["name"], opts["value"]
    changing = value is not None or opts["undo"]
    require(name or not (opts["undo"] or opts["history"]), "Name a setting. Run dailies settings.")
    require(not ((opts["api_token"] or opts["api_off"]) and name), "Use the API options alone.")
    require(not (opts["history"] and value), "Choose a new value or --history.")
    require(
        changing or not (opts["preview"] or opts["revision"] is not None),
        "Use --preview and --revision with a new value or --undo.",
    )
    root = location(path, viewer)
    if opts["api_token"]:
        token = api_token(root)
        print(json.dumps(dict(schema=SCHEMA, token=token)) if as_json else token)
        return 0
    if opts["api_off"]:
        (root / TOKEN).unlink(missing_ok=True)
        print(json.dumps(dict(schema=SCHEMA, token=None)) if as_json else "The local API is off.")
        return 0
    if changing:
        result = change(
            root,
            name,
            value,
            undo=opts["undo"],
            revision=opts["revision"],
            preview=opts["preview"],
            route="CLI",
            actor=actor,
        )
        if as_json:
            print(json.dumps(dict(schema=SCHEMA, preview=opts["preview"], setting=result)))
        elif result["result"] == "unchanged":
            print(f"{name} is already {result['value']}. Nothing changed.")
        else:
            print(
                f"{name} · {result['previous']} → {result['value']}"
                + (" · Preview only" if opts["preview"] else "")
            )
        return 0
    if opts["history"]:
        rows = history(root, name)
        if as_json:
            print(json.dumps(dict(schema=SCHEMA, name=name, history=rows), ensure_ascii=False))
            return 0
        for row in rows:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(row["at"]))
            undone = " · Undo" if "undoes" in row else ""
            print(f"{when} · {row['previous']} → {row['value']} · {row['actor']} · {row['route']}{undone}")
        if not rows:
            print(f"{name} has not been changed.")
        return 0
    rows = everything(root)
    if name:
        rows = [row for row in rows if row["name"] == known(name)]
    if as_json:
        print(json.dumps(dict(schema=SCHEMA, settings=rows)))
        return 0
    for row in rows:
        print(f"{row['name']} · {row['value']}" + ("" if row["revision"] else " · Default"))
        print(f"  {row['label']} · {', '.join(row['values'])}")
    return 0
