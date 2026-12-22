"""What Jira and GitHub last said about linked items, and when somebody last checked.

Dailies never contacts either service. An assistant or script reads them and sends updates.
"""

import json
import re
import sqlite3
from urllib.parse import urlsplit

from . import projects
from .tracker import require, web_url

TOPIC = "dailies.update.v1"
NAMES = {"jira": "Jira", "github": "GitHub"}
MAX_AGE = 60 * 60  # Seconds. After this, a status is shown as old.
MAX_ITEMS = 500
SHORTHAND = re.compile(r"([\w.-]+/[\w.-]+)#([1-9][0-9]*)")
GITHUB_PATH = re.compile(r"/([\w.-]+/[\w.-]+)/(?:issues|pull)/([1-9][0-9]*)/?")
JIRA_PATH = re.compile(r"/(?:[\w.-]+/)*browse/([A-Za-z][A-Za-z0-9_]*-[1-9][0-9]*)/?")
LINKS = (
    "(json_extract(event,'$.refs[0]') IS NOT NULL OR json_extract(event,'$.attachment.url') IS NOT NULL"
    " OR json_extract(event,'$.kind')='pr')"
)
STATUS = "json_extract(event,'$.source_item') IS NOT NULL"
CHANGED = "json_extract(event,'$.payload.happened_at')"
TABLE = """CREATE TABLE IF NOT EXISTS source_checks(
    project TEXT NOT NULL,source TEXT NOT NULL,checked REAL,failed REAL,reason TEXT,
    PRIMARY KEY(project,source))"""
# Work then grows with the number of links, not with the length of each item's history.
INDEXES = (
    f"CREATE INDEX IF NOT EXISTS source_links ON events(feature) WHERE {LINKS}",
    f"""CREATE INDEX IF NOT EXISTS source_statuses
        ON events(feature,json_extract(event,'$.source_item'),{CHANGED}) WHERE {STATUS}""",
)


def ensure_table(db: sqlite3.Connection) -> None:
    db.execute(TABLE)
    for index in INDEXES:
        db.execute(index)


def available(db: sqlite3.Connection) -> bool:
    return bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_checks'").fetchone()
    )


def item(link: str) -> tuple[str, str, str] | None:
    """Return the source, a stable identity and a short name. Issues and PRs share GitHub's numbers."""
    if match := SHORTHAND.fullmatch(link):
        return "github", f"github.com/{match[1]}#{match[2]}".casefold(), f"{match[1]}#{match[2]}"
    if not web_url(link, issue=True):
        return None
    parts = urlsplit(link)
    host = parts.netloc.casefold()
    if match := GITHUB_PATH.fullmatch(parts.path):
        return "github", f"{host}/{match[1]}#{match[2]}".casefold(), f"{match[1]}#{match[2]}"
    if match := JIRA_PATH.fullmatch(parts.path):
        return "jira", f"{host}{parts.path.rstrip('/')}".casefold(), match[1].upper()
    return None


def linked(db: sqlite3.Connection, scope: str, value: str) -> list[dict]:
    """List each issue's Jira and GitHub items in link order, for one issue or one project."""
    found = {}
    for key, at, refs, url, ref in db.execute(
        f"""SELECT e.feature,json_extract(event,'$.at'),json_extract(event,'$.refs'),
                   json_extract(event,'$.attachment.url'),
                   CASE json_extract(event,'$.kind') WHEN 'pr' THEN json_extract(event,'$.ref') END
            FROM summaries s CROSS JOIN events e ON e.feature=s.feature
            WHERE s.{scope}=? AND {LINKS} ORDER BY e.feature,e.seq""",
        (value,),
    ):
        for link in [*json.loads(refs or "[]"), url, ref]:
            if link and (known := item(link)):
                source, identity, name = known
                found.setdefault(
                    (key, identity),
                    dict(
                        issue=key,
                        identity=identity,
                        source=source,
                        name=name,
                        link=web_url(link),
                        linked_at=at,
                    ),
                )
    return list(found.values())


def latest(db: sqlite3.Connection, key: str, identity: str) -> dict | None:
    """Return the newest reported change. Reports can arrive late, and a tie goes to the later one."""
    row = db.execute(
        f"""SELECT json_extract(event,'$.payload') FROM events
            WHERE feature=? AND json_extract(event,'$.source_item')=? AND {STATUS}
            ORDER BY {CHANGED} DESC,seq DESC LIMIT 1""",
        (key, identity),
    ).fetchone()
    return json.loads(row[0]) if row else None


def record_check(db: sqlite3.Connection, update: dict, project: str, happened: float) -> bool:
    """Keep only the newest good and failed check. Return False if nothing changed."""
    ensure_table(db)
    failed = update["data"]["result"] == "failed"
    column = "failed" if failed else "checked"
    key = (project, update["source"])
    db.execute("INSERT OR IGNORE INTO source_checks(project,source) VALUES (?,?)", key)
    changed = db.execute(
        f"UPDATE source_checks SET {column}=? WHERE project=? AND source=? AND coalesce({column},-1)<?",
        (happened, *key, happened),
    ).rowcount
    if changed and failed:
        db.execute(
            "UPDATE source_checks SET reason=? WHERE project=? AND source=?",
            (update["data"]["reason"], *key),
        )
    return bool(changed)


def revision(db: sqlite3.Connection) -> list[tuple] | None:
    """Change whenever any check does. There are at most two short rows per project."""
    if not available(db):
        return None
    return db.execute(
        "SELECT project,source,checked,failed FROM source_checks ORDER BY project,source"
    ).fetchall()


def checks(db: sqlite3.Connection, project: str, now: float) -> dict[str, dict]:
    """Return each source's last checks for a project name."""
    rows = (
        db.execute(
            """SELECT c.source,c.checked,c.failed,c.reason FROM source_checks c
               JOIN project_registry p ON p.id=c.project WHERE p.name=?""",
            (project,),
        ).fetchall()
        if available(db) and projects.available(db)
        else []
    )
    result = {}
    for source, checked, failed, reason in rows:
        failing = failed is not None and failed > (checked or 0)
        result[source] = dict(
            source=source,
            checked_at=checked,
            failed_at=failed if failing else None,
            reason=reason if failing else None,
            state=state(checked, failing, now),
        )
    return result


def state(checked: float | None, failing: bool, now: float) -> str:
    return (
        "failed"
        if failing
        else "unchecked"
        if checked is None
        else "old"
        if now - checked > MAX_AGE
        else "current"
    )


def covered(linked_at: float, checked: float | None) -> bool:
    """Tell whether a check began after the link. A time in whole seconds covers that whole second."""
    return checked is not None and checked >= (linked_at if checked % 1 else int(linked_at))


def report(db: sqlite3.Connection, row: dict, check: dict, now: float) -> dict:
    """Add the last status and its age. A failed or old check never makes a status look current."""
    from .status_updates import seconds

    update = latest(db, row["issue"], row["identity"])
    times = [check["checked_at"]] if check and covered(row["linked_at"], check["checked_at"]) else []
    if update:
        times.append(seconds(update["observed_at"]))
    checked = max(times, default=None)
    failing = bool(check) and check["failed_at"] is not None and check["failed_at"] > (checked or 0)
    return dict(
        issue=row["issue"],
        source=row["source"],
        name=row["name"],
        link=row["link"],
        status=update and update["data"]["status"],
        changed_by=update and update["actor"],
        changed_at=update and seconds(update["happened_at"]),
        checked_at=checked,
        failed_at=check["failed_at"] if failing else None,
        reason=check["reason"] if failing else None,
        state=state(checked, failing, now),
    )


def issue(db: sqlite3.Connection, feature, now: float) -> list[dict]:
    """Return an issue's items once anything was reported about them."""
    if not available(db):
        return []
    rows = linked(db, "feature", feature.key)
    found = checks(db, feature.project, now)
    reports = [report(db, row, found.get(row["source"], {}), now) for row in rows]
    return [row for row in reports if row["status"] or row["source"] in found]


def overview(db: sqlite3.Connection, project: str, now: float, offset: int, limit: int) -> dict:
    """List what to check for a project: every linked item, its last status and the last check."""
    found = checks(db, project, now)
    rows = linked(db, "project", project)
    names = {row["source"] for row in rows} | found.keys()
    registered = (
        db.execute("SELECT id FROM project_registry WHERE name=?", (project,)).fetchone()
        if projects.available(db)
        else None
    )
    empty = dict(checked_at=None, failed_at=None, reason=None, state="unchecked")
    return dict(
        schema="dailies.sources.v1",
        project=project,
        project_id=registered and registered[0],
        sources=[found.get(name) or dict(empty, source=name) for name in sorted(names)],
        items=[report(db, row, found.get(row["source"], {}), now) for row in rows[offset : offset + limit]],
        items_total=len(rows),
    )


def arguments(sub, clean) -> None:
    label = "Show linked Jira and GitHub items and when they were last checked"
    parser = sub.add_parser("sources", help=label, description=label)
    parser.add_argument(
        "project",
        nargs="?",
        type=clean,
        help="project name (default: the project this repository is linked to)",
    )
    parser.add_argument("--offset", type=int, default=0, metavar="N", help="skip the first N items")
    parser.add_argument(
        "--limit",
        type=int,
        default=100,
        metavar="N",
        help=f"items to list, 1 to {MAX_ITEMS} (default: 100)",
    )
    parser.add_argument("--json", action="store_true")


def current_project(db: sqlite3.Connection) -> str:
    from .status_updates import linked_project

    remote, _ = projects.checkout_remote(".")
    row = linked_project(db, remote)
    require(
        row, f"{remote} is not linked to a project. Name one, or use dailies project repo PROJECT --add."
    )
    return row[1]


def age(seconds: float) -> str:
    minutes = max(0, int(seconds // 60))
    if minutes < 60:
        return f"{minutes} min ago" if minutes else "just now"
    return f"{minutes // 60} h ago" if minutes < 24 * 60 else f"{minutes // (24 * 60)} d ago"


def checked_text(row: dict, now: float) -> str:
    """Say how much to trust a status, in words that do not depend on color."""
    last = f"checked {age(now - row['checked_at'])}" if row["checked_at"] is not None else "never checked"
    if row["state"] == "failed":
        earlier = last if row["checked_at"] is None else f"old, last {last}"
        return f"couldn't check {age(now - row['failed_at'])}: {row['reason']} · {earlier}"
    return last + (" · old" if row["state"] == "old" else "")


def line(row: dict, now: float) -> str:
    status = row["status"] or "Status not reported"
    moved = f" · {row['changed_by']}, {age(now - row['changed_at'])}" if row["status"] else ""
    return f"{NAMES[row['source']]} {row['name']} · {status}{moved} · {checked_text(row, now)}"


def command(store, opts: dict, as_json: bool) -> int:
    require(opts["offset"] >= 0, "Choose --offset of 0 or more.")
    require(1 <= opts["limit"] <= MAX_ITEMS, f"Choose --limit from 1 to {MAX_ITEMS}.")
    store.db.execute("BEGIN")
    project = opts["project"] or current_project(store.db)
    known = store.db.execute("SELECT 1 FROM summaries WHERE project=? LIMIT 1", (project,)).fetchone()
    require(known, f"No issues in {project}. Check dailies project list.")
    now = store.clock()
    result = overview(store.db, project, now, opts["offset"], opts["limit"])
    if as_json:
        print(json.dumps(result, ensure_ascii=False))
        return 0
    print(f"{project} · {result['items_total']} linked Jira and GitHub items")
    for row in result["sources"]:
        print(f"{NAMES[row['source']]} · {checked_text(row, now)}")
    for row in result["items"]:
        print(f"  {row['issue']} · {line(row, now)}")
    shown = opts["offset"] + len(result["items"])
    if shown < result["items_total"]:
        print(f"More items. Use --offset {shown}.")
    return 0
