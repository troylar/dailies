"""Personal view settings. The screen, command line, local API and MCP all change them here.

Settings belong to one person in one workspace. They are kept in a private folder, outside the
database, so changing one never adds to an issue's history and never syncs to a team.
"""

import hmac
import json
import os
import secrets
import time
import webbrowser
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

from . import vault
from .publishing import write_snapshot
from .seen import folder, locked_folder
from .storage import Store
from .tracker import Error, require

SCHEMA = "dailies.settings.v1"
FILE = "settings.json"
TOKEN = "api-token"
MAX_HISTORY = 500  # Changes kept for each setting. The oldest are dropped first.
PRIORITY = "sidebar-priority"
ROUTES = ("Screen", "CLI", "API", "MCP")


@dataclass(frozen=True)
class Setting:
    label: str
    values: tuple[str, ...]  # The first value is the default.
    applies: str
    per_issue: bool = False  # Each issue has its own value.
    address: bool = False  # Also accepts a web address or an HTML file.


SETTINGS = {
    "appearance": Setting(
        "Light or dark colors", ("system", "light", "dark"), "Every page of your web view"
    ),
    "issue-order": Setting(
        "Order of the issue list",
        ("recent", "roadmap", "priority", "start", "due", "oldest", "project"),
        "The issue list in your web view",
    ),
    PRIORITY: Setting(
        "Place of one issue in the sidebar",
        ("normal", "pinned", "deprioritized"),
        "One issue in your web view",
        per_issue=True,
    ),
    "sightline-link": Setting(
        "Where your Sightline opens",
        ("none",),
        "The tools in the top corner of your web view",
        address=True,
    ),
    "flightdeck-link": Setting(
        "Where your Flightdeck opens",
        ("none",),
        "The tools in the top corner of your web view",
        address=True,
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
            and allowed(entry["name"], entry["value"])
            and type(entry["revision"]) is int
            and isinstance(entry.get("issue"), str) is SETTINGS[entry["name"]].per_issue
            for entry in entries
        )
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        raise Error(f"Cannot read your settings. Check {root / FILE}.") from exc
    require(valid, f"Unknown value in your settings. Check {root / FILE}.")
    return entries


def earlier_priorities(root: Path) -> list[dict]:
    """Return sidebar priorities saved before they had a history, as entries with revision 0.

    The older file is only read. A later choice for the same issue replaces its value.
    """
    file = root.parents[1] / "priorities" / root.name / "issues.json"
    try:
        content = json.loads(file.read_text(encoding="utf-8"))
        valid = isinstance(content, dict) and all(
            value in SETTINGS[PRIORITY].values for value in content.values()
        )
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        raise Error(f"Cannot read your sidebar priorities. Check {file}.") from exc
    require(valid, f"Unknown value in your sidebar priorities. Check {file}.")
    return [dict(name=PRIORITY, issue=issue, value=value, revision=0) for issue, value in content.items()]


def load(root: Path, name: str) -> list[dict]:
    """Return every entry that can decide the value of one setting, oldest first."""
    return [*(earlier_priorities(root) if name == PRIORITY else ()), *read(root)]


def latest(entries: list[dict], name: str, issue: str | None) -> dict | None:
    """Return the entry that decides the current value."""
    return next(
        (entry for entry in reversed(entries) if (entry["name"], entry.get("issue")) == (name, issue)), None
    )


def by_issue(entries: list[dict], name: str = PRIORITY) -> dict[str, dict]:
    """Return the current value and revision of every issue that has had a choice."""
    return {
        entry["issue"]: dict(value=entry["value"], revision=entry["revision"])
        for entry in entries
        if entry["name"] == name
    }


def web_address(value: str) -> bool:
    """Accept only addresses that are safe to put in a link."""
    try:
        parts = urlsplit(value)
        return (
            parts.scheme in ("http", "https")
            and bool(parts.hostname)
            and not (parts.username or parts.password)
            and value.isprintable()
            and " " not in value
        )
    except ValueError:
        return False


def allowed(name: str, value) -> bool:
    setting = SETTINGS[name]
    return value in setting.values or (
        setting.address and isinstance(value, str) and (value.startswith("file:///") or web_address(value))
    )


def checked(name: str, value: str) -> str:
    """Return the value to save. A file becomes a full file address, so it opens from anywhere."""
    setting = SETTINGS[name]
    if value in setting.values:
        return value
    require(setting.address, f"Unknown value for {name}. Choose " + ", ".join(setting.values) + ".")
    if web_address(value):
        return value
    try:
        local = url2pathname(urlsplit(value).path) if value.startswith("file:///") else value
        file = Path(local).expanduser().resolve()
        found = file.suffix.lower() in (".html", ".htm") and file.is_file()
    except (OSError, ValueError, RuntimeError):
        found = False
    require(found, f"Cannot open that for {name}. Use a web address, the path of an HTML file, or none.")
    return file.as_uri()


def open_link(root: Path, payload) -> None:
    """Open a linked HTML file. A web page cannot open a file itself, so it names only the tool."""
    name = f"{payload.get('tool')}-link" if isinstance(payload, dict) else ""
    require(name in SETTINGS, "Choose sightline or flightdeck.")
    value = describe(read(root), name)["value"]
    require(value.startswith("file:"), "That tool is not linked to a file.")
    require(checked(name, value) and webbrowser.open(value), "Could not open that file.")


def describe(entries: list[dict], name: str, issue: str | None = None) -> dict:
    """Describe one setting. Revision 0 means that nobody has chosen a value here yet."""
    setting = SETTINGS[name]
    if setting.per_issue and issue is None:
        chosen = by_issue(entries, name).items()
        return dict(
            name=name,
            label=setting.label,
            default=setting.values[0],
            values=list(setting.values),
            applies=setting.applies,
            issues=[dict(issue=key, **row) for key, row in chosen if row["value"] != setting.values[0]],
        )
    last = latest(entries, name, issue)
    return dict(
        name=name,
        **(dict(issue=issue) if setting.per_issue else {}),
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
    return [describe(load(root, name), name) for name in SETTINGS]


def current(entries: list[dict]) -> dict[str, dict]:
    """Return only what the web view needs on each refresh. Issues carry their own settings."""
    rows = [describe(entries, name) for name, setting in SETTINGS.items() if not setting.per_issue]
    return {row["name"]: dict(value=row["value"], revision=row["revision"]) for row in rows}


def history(root: Path, name: str, issue: str | None = None) -> list[dict]:
    """List changes to one setting, newest first. Without an issue, include every issue."""
    known(name)
    require(issue is None or SETTINGS[name].per_issue, f"{name} is not set for each issue.")
    return [
        entry
        for entry in reversed(read(root))
        if entry["name"] == name and issue in (None, entry.get("issue"))
    ]


def require_issue(path: str | Path, issue: str) -> None:
    with closing(Store(path, read_only=True).db) as db:
        found = db.execute("SELECT 1 FROM summaries WHERE feature=?", (issue,)).fetchone()
    require(found, "Unknown issue.")


def change(
    root: Path,
    name,
    value=None,
    *,
    issue: str | None = None,
    undo: bool = False,
    revision: int | None = None,
    preview: bool = False,
    route: str,
    actor: str,
) -> dict:
    """Set or undo one setting. Repeating a value does nothing. Repeating an undo needs a revision."""
    known(name)
    require(
        SETTINGS[name].per_issue is (issue is not None),
        f"{name} is not set for each issue." if issue is not None else f"Name the issue for {name}.",
    )
    require(route in ROUTES, "Unknown route.")
    require(undo is (value is None), "Choose a value or undo, not both.")
    require(revision is None or (type(revision) is int and revision >= 0), "Use a revision of 0 or more.")
    value = None if undo else checked(name, value)
    if preview:
        return apply(load(root, name), name, issue, value, undo, revision)[0]
    with locked_folder(root):
        entries = read(root)
        result, entry = apply(load(root, name), name, issue, value, undo, revision)
        if entry:
            entry.update(route=route, actor=actor, at=time.time())
            own = [row for row in entries if row["name"] == name]
            if len(own) >= MAX_HISTORY:
                # Keep the latest choice for every other issue, however old it is.
                newest = {row.get("issue"): row for row in own}
                spare = (row for row in own if row.get("issue") == issue or newest[row["issue"]] is not row)
                if oldest := next(spare, None):
                    entries.remove(oldest)
            body = dict(version=1, history=[*entries, entry])
            write_snapshot(root / FILE, json.dumps(body, ensure_ascii=False))
    return result


def apply(
    entries: list[dict], name: str, issue: str | None, value, undo: bool, revision: int | None
) -> tuple[dict, dict | None]:
    """Return the outcome and the entry to add, if anything changes."""
    before, last = describe(entries, name, issue), latest(entries, name, issue)
    target = f"{name} for {issue}" if issue else name
    if undo:
        require(before["revision"], f"{target} has not been changed, so there is nothing to undo.")
        value = last["previous"]
    elif last and value == before["value"]:
        return dict(before, result="unchanged", previous=value), None
    if revision is not None and revision != before["revision"]:
        raise Conflict(
            f"{target} was changed to {before['value']} first. Check it and choose again.", before
        )
    entry = dict(
        revision=max((row["revision"] for row in entries), default=0) + 1,
        name=name,
        **(dict(issue=issue) if issue else {}),
        value=value,
        previous=before["value"],
    )
    if undo:
        entry["undoes"] = before["revision"]
    return dict(describe([*entries, entry], name, issue), result="changed", previous=before["value"]), entry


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


def request(path: str | Path, root: Path, payload, *, route: str, actor: str) -> dict:
    """Apply one JSON request from the screen or the API."""
    require(
        isinstance(payload, dict)
        and payload.keys() <= {"name", "issue", "value", "undo", "revision", "preview"}
        and all(type(payload.get(flag, False)) is bool for flag in ("undo", "preview"))
        and all(isinstance(payload.get(field, ""), str) for field in ("value", "issue")),
        "Send a name with a value or undo, and optionally issue, revision and preview.",
    )
    require(
        not payload.get("undo") or type(payload.get("revision")) is int,
        "Send the current revision with undo, so a retry cannot undo twice.",
    )
    if "issue" in payload:
        require_issue(path, payload["issue"])
    return change(root, payload.pop("name", None), route=route, actor=actor, **payload)


def arguments(sub, clean) -> None:
    label = "Show or change how your web view looks and sorts"
    parser = sub.add_parser("settings", help=label, description=label)
    parser.add_argument("name", nargs="?", type=clean, help="setting to show or change (default: all)")
    parser.add_argument("value", nargs="?", type=clean, help="new value")
    parser.add_argument(
        "--issue", metavar="KEY", type=clean, help="issue, for a setting that each issue has"
    )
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
    name, value, issue = opts["name"], opts["value"], opts["issue"]
    changing = value is not None or opts["undo"]
    require(name or not (opts["undo"] or opts["history"] or issue), "Name a setting. Run dailies settings.")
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
    if issue:
        require_issue(path, issue)
    target = f" · {issue}" if issue else ""
    if changing:
        result = change(
            root,
            name,
            value,
            issue=issue,
            undo=opts["undo"],
            revision=opts["revision"],
            preview=opts["preview"],
            route="CLI",
            actor=actor,
        )
        if as_json:
            print(json.dumps(dict(schema=SCHEMA, preview=opts["preview"], setting=result)))
        elif result["result"] == "unchanged":
            print(f"{name}{target} is already {result['value']}. Nothing changed.")
        else:
            print(
                f"{name}{target} · {result['previous']} → {result['value']}"
                + (" · Preview only" if opts["preview"] else "")
            )
        return 0
    if opts["history"]:
        rows = history(root, name, issue)
        if as_json:
            print(json.dumps(dict(schema=SCHEMA, name=name, history=rows), ensure_ascii=False))
            return 0
        for row in rows:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(row["at"]))
            undone = " · Undo" if "undoes" in row else ""
            key = f"{row['issue']} · " if "issue" in row and not issue else ""
            print(
                f"{when} · {key}{row['previous']} → {row['value']} · {row['actor']} · {row['route']}{undone}"
            )
        if not rows:
            print(f"{name}{target} has not been changed.")
        return 0
    if issue:
        require(SETTINGS[known(name)].per_issue, f"{name} is not set for each issue.")
    rows = [describe(load(root, known(name)), name, issue)] if name else everything(root)
    if as_json:
        print(json.dumps(dict(schema=SCHEMA, settings=rows)))
        return 0
    for row in rows:
        if "issues" in row:
            count = len(row["issues"])
            print(
                f"{row['name']} · {count or 'No'} issue{'' if count == 1 else 's'} changed from {row['default']}"
            )
            for each in row["issues"] if name else ():
                print(f"  {each['issue']} · {each['value']}")
        else:
            chosen = row["revision"] or row["value"] != row["default"]
            print(f"{row['name']}{target} · {row['value']}" + ("" if chosen else " · Default"))
        print(
            f"  {row['label']} · {', '.join(row['values'])}"
            + (", a web address or an HTML file" if SETTINGS[row["name"]].address else "")
        )
    return 0
