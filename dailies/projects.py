"""Local project records, their repositories and permanent hidden IDs."""

import getpass
import json
import os
import sqlite3
import sys
import uuid
from pathlib import Path

from . import privacy
from .tracker import Error, require

EMPTY = "No projects yet. Create one with dailies plan KEY TITLE --project NAME."


def available(db: sqlite3.Connection) -> bool:
    """The three tables are always created together, on the first write that needs one."""
    return bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_registry'").fetchone()
    )


def ensure_tables(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS project_registry(
        id TEXT PRIMARY KEY,name TEXT NOT NULL UNIQUE,created REAL NOT NULL,actor TEXT,origin TEXT NOT NULL)""")
    # One project per repository. Hosts treat owner and repository names as case-insensitive.
    db.execute("""CREATE TABLE IF NOT EXISTS project_repositories(
        remote TEXT PRIMARY KEY COLLATE NOCASE,project TEXT NOT NULL,added REAL NOT NULL,
        actor TEXT NOT NULL,origin TEXT NOT NULL,checkout TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS repositories_by_project ON project_repositories(project)")
    # Issues without a row predate stored IDs and keep the value derived in Store.identify.
    db.execute("""CREATE TABLE IF NOT EXISTS issue_identities(
        first INTEGER PRIMARY KEY,id TEXT NOT NULL UNIQUE)""")


def register(db: sqlite3.Connection, name: str, at: float, actor: str | None, origin: str) -> str:
    """Return the project's permanent ID, storing one if missing. Caller holds the writer lock."""
    if not available(db):
        ensure_tables(db)
    row = db.execute("SELECT id FROM project_registry WHERE name=?", (name,)).fetchone()
    if row:
        return row[0]
    uid = str(uuid.uuid4())
    db.execute("INSERT INTO project_registry VALUES (?,?,?,?,?)", (uid, name, at, actor, origin))
    return uid


def register_issue(db: sqlite3.Connection, first: int) -> None:
    """Store a random ID with a new issue. Copies of one database can reuse event numbers."""
    db.execute("INSERT INTO issue_identities VALUES (?,?)", (first, str(uuid.uuid4())))


def issue_id(db: sqlite3.Connection, first: int) -> str | None:
    if not available(db):
        return None
    row = db.execute("SELECT id FROM issue_identities WHERE first=?", (first,)).fetchone()
    return row[0] if row else None


def listing(db: sqlite3.Connection) -> list[dict]:
    """Count issues through the project index. Never load an issue summary."""
    projects = {
        name: dict(id=None, project=name, issues=count, repos=[])
        for name, count in db.execute("SELECT project,count(*) FROM summaries GROUP BY project")
    }
    # A project can have default stages, a milestone plan or a team policy before its first issue.
    for (name,) in db.execute(
        """SELECT project FROM stage_defaults UNION SELECT project FROM milestone_plans
           UNION SELECT project FROM policy_rollouts"""
    ):
        projects.setdefault(name, dict(id=None, project=name, issues=0, repos=[]))
    if available(db):
        names = {}
        for uid, name in db.execute("SELECT id,name FROM project_registry"):
            names[uid] = name
            projects.setdefault(name, dict(id=None, project=name, issues=0, repos=[]))["id"] = uid
        for owner, remote, added, actor in db.execute(
            "SELECT project,remote,added,actor FROM project_repositories ORDER BY remote"
        ):
            projects[names[owner]]["repos"].append(dict(remote=remote, added=added, actor=actor))
    return sorted(projects.values(), key=lambda row: (row["project"].casefold(), row["project"]))


def find(db: sqlite3.Connection, name: str) -> dict:
    row = next((row for row in listing(db) if row["project"] == name), None)
    require(row, f"Unknown project {name}. Run dailies project list.")
    return row


def normalize(url: str) -> str | None:
    """Reduce an SSH or HTTPS remote to host/owner/name. Drops credentials and the scheme."""
    from .live_tools import remote_parts

    # Also accept the printed form, such as github.com/example/portal.
    parts = remote_parts(url) or ("://" not in url and "@" not in url and remote_parts("https://" + url))
    return f"{parts[1]}/{parts[2]}" if parts else None


def origin(directory: str) -> str:
    """Read origin from local Git configuration and return its normalized form."""
    from . import branch_distance

    place = "the current directory" if directory == "." else directory
    url = branch_distance.read(directory, "config", "--local", "--get", "remote.origin.url")
    require(url, f"No origin remote in {place}.")
    remote = normalize(url)
    # Never repeat the configured URL. It can contain credentials.
    require(remote, f"Unsupported origin remote in {place}. Use an SSH or HTTPS repository URL.")
    return remote


def checkout_remote(directory: str) -> tuple[str, str]:
    """Return the normalized origin of a checkout and its root."""
    from . import branch_distance

    remote = origin(directory)
    root = branch_distance.read(directory, "rev-parse", "--show-toplevel")
    return remote, str(Path(root or directory).resolve())


def linked_project(db: sqlite3.Connection, repository: str) -> tuple[str, str] | None:
    """Return the ID and name of the project that owns a repository."""
    if not available(db):
        return None
    return db.execute(
        """SELECT p.id,p.name FROM project_repositories r
           JOIN project_registry p ON p.id=r.project WHERE r.remote=?""",
        (repository,),
    ).fetchone()


def repository_project(db: sqlite3.Connection | None, directory: str = ".") -> dict:
    """Find the project that owns the checkout in a directory. Say why when there is none."""
    try:
        remote = origin(directory)
    except Error as exc:
        return dict(project=None, id=None, remote=None, reason=str(exc))
    if row := db and linked_project(db, remote):
        return dict(project=row[1], id=row[0], remote=remote, reason=None)
    reason = f"{remote} is not linked to a project. Link it with dailies project repo PROJECT --add."
    return dict(project=None, id=None, remote=remote, reason=reason)


def current(db: sqlite3.Connection | None, directory: str = ".", *, flag: str | None = None) -> dict:
    """Choose the project for work in a directory: a flag, then DAILIES_PROJECT, then the repository."""
    found = repository_project(db, directory)
    name, source = flag, "flag"
    if not name:
        name, source = os.environ.get("DAILIES_PROJECT"), "env"
    if not name:
        return dict(found, source="repository" if found["project"] else "none", conflicts=[])
    row = db and available(db) and db.execute("SELECT id FROM project_registry WHERE name=?", (name,))
    uid = row and row.fetchone()
    require(name.isprintable(), "Use printable characters in DAILIES_PROJECT.")
    differs = found["project"] not in (None, name)
    return dict(
        project=name,
        id=uid[0] if uid else None,
        remote=found["remote"],
        reason=None,
        source=source,
        conflicts=[dict(project=found["project"], source="repository")] if differs else [],
    )


def explain(row: dict) -> str:
    """Describe a chosen project in one line."""
    source = {"repository": "from repository", "env": "from DAILIES_PROJECT"}.get(row.get("project_source"))
    linked = [f"this repository is linked to {other['project']}" for other in row["conflicts"]]
    return " · ".join(filter(None, ("Project " + row["project"], source, *linked)))


def saved_to(db: sqlite3.Connection, key: str) -> dict | None:
    """Name the project an update went to. Silent outside a linked repository."""
    if not available(db) or not db.execute("SELECT 1 FROM project_repositories").fetchone():
        return None
    found = repository_project(db)["project"]
    if not found:
        return None
    name = db.execute("SELECT project FROM summaries WHERE feature=?", (key,)).fetchone()[0]
    conflicts = [dict(project=found, source="repository")] if name != found else []
    return dict(project=name, conflicts=conflicts)


def link(store, name: str, actor: str, remote: str, checkout: str | None) -> str:
    """Link one repository. Repeating the request changes nothing."""
    privacy.screen((name, actor, store.origin, remote, checkout), "project repository")
    db = store.db
    with db:
        db.execute("BEGIN IMMEDIATE")
        find(db, name)
        if available(db):
            row = db.execute(
                """SELECT p.name,r.checkout FROM project_repositories r
                   JOIN project_registry p ON p.id=r.project WHERE r.remote=?""",
                (remote,),
            ).fetchone()
            if row:
                require(row[0] == name, f"{remote} is already linked to {row[0]}. Remove it there first.")
                if checkout and row[1] is None:
                    db.execute(
                        "UPDATE project_repositories SET checkout=? WHERE remote=?", (checkout, remote)
                    )
                return "already linked"
        now = store.clock()
        uid = register(db, name, now, actor, store.origin)
        db.execute(
            "INSERT INTO project_repositories VALUES (?,?,?,?,?,?)",
            (remote, uid, now, actor, store.origin, checkout),
        )
        return "linked"


def unlink(store, name: str, remote: str) -> str:
    db = store.db
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = find(db, name)
        require(
            remote.casefold() in {repo["remote"].casefold() for repo in row["repos"]},
            f"{remote} is not linked to {name}.",
        )
        db.execute("DELETE FROM project_repositories WHERE remote=?", (remote,))
        return "removed"


def arguments(sub, clean) -> None:
    parser = sub.add_parser("project", help="List projects and link their repositories")
    commands = parser.add_subparsers(dest="operation", required=True)
    for name, label in (
        ("list", "List projects with their issue counts and repositories"),
        ("show", "Show one project and its repositories"),
        ("repo", "Link or unlink a repository. A project can have several"),
        ("current", "Show which project this directory belongs to, and why"),
    ):
        command = commands.add_parser(name, help=label, description=label)
        if name == "current":
            command.add_argument(
                "--path", type=clean, metavar="DIR", help="checkout to look at (default: current directory)"
            )
        elif name != "list":
            command.add_argument("project", type=clean)
        if name == "repo":
            change = command.add_mutually_exclusive_group(required=True)
            change.add_argument(
                "--add", action="store_true", help="link the origin of a checkout, or --remote"
            )
            change.add_argument(
                "--remove",
                type=clean,
                metavar="REMOTE",
                help="unlink, for example github.com/example/portal",
            )
            source = command.add_mutually_exclusive_group()
            source.add_argument(
                "--path", type=clean, metavar="DIR", help="local checkout (default: current directory)"
            )
            source.add_argument("--remote", type=clean, metavar="URL", help="link without a local checkout")
        command.add_argument("--json", action="store_true")


def writing(opts: dict) -> bool:
    return opts["operation"] == "repo"


def heading(row: dict) -> str:
    return f"{row['project']} · {row['issues']:,} issue{'' if row['issues'] == 1 else 's'}"


def command(store, opts: dict, as_json: bool) -> int:
    if writing(opts):
        name = opts["project"]
        if value := opts["remove"]:
            require(not (opts["path"] or opts["remote"]), "Use --path or --remote with --add.")
            remote = normalize(value)
            require(remote, "Use the linked remote, such as github.com/example/portal.")
            result = unlink(store, name, remote)
        else:
            checkout = None
            if opts["remote"]:
                remote = normalize(opts["remote"])
                require(remote, "Use an SSH or HTTPS repository URL.")
            else:
                remote, checkout = checkout_remote(opts["path"] or ".")
            actor = os.environ.get("DAILIES_USER") or getpass.getuser()
            result = link(store, name, actor, remote, checkout)
        if as_json:
            print(json.dumps(dict(result=result, project=name, remote=remote), ensure_ascii=False))
        else:
            print(f"{name} · {remote} · {result}")
        return 0
    from .display import clock

    store.db.execute("BEGIN")
    if opts["operation"] == "current":
        row = current(store.db, opts["path"] or ".")
        for other in row["conflicts"]:
            print(f"This repository is linked to {other['project']}.", file=sys.stderr)
        if as_json:
            print(json.dumps(row, ensure_ascii=False))
        else:
            chosen = dict(project=row["project"], project_source=row["source"], conflicts=[])
            print(explain(chosen) if row["project"] else "No project · " + row["reason"])
        return 0
    if opts["operation"] == "show":
        row = find(store.db, opts["project"])
        if as_json:
            print(json.dumps(row, ensure_ascii=False))
            return 0
        print(heading(row))
        for repo in row["repos"]:
            print(f"  {repo['remote']} · added {clock(repo['added'], '%Y-%m-%d')} by {repo['actor']}")
        if not row["repos"]:
            print("  No repositories. Link one with dailies project repo PROJECT --add.")
        return 0
    rows = listing(store.db)
    if as_json:
        print(json.dumps(rows, ensure_ascii=False))
        return 0
    for row in rows:
        print(" · ".join([heading(row), *(repo["remote"] for repo in row["repos"])]))
    if not rows:
        print(EMPTY)
    return 0
