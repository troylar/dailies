"""One versioned update format for people, assistants, Git and other tools.

An update reports something that already happened. It never finishes a task or confirms delivery.
"""

import hashlib
import json
import re
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from . import policy, privacy, projects, sources
from .repository_evidence import is_commit
from .tracker import Error, require, web_url

TOPIC = sources.TOPIC
VERSION = 1
MAX_INPUT = 256 * 1024
MAX_BATCH = 100
MAX_SUBJECT = 300
MAX_STATUS = 100
MAX_ADDRESSES = 20
MERGE_PATH = re.compile(r".*/pull-requests/[1-9][0-9]*(?:/overview)?/?")  # Bitbucket
CLOCK_SKEW = 5 * 60
KINDS = ("note", "commit", "commit_replaced", "status", "source_check")
ISSUE_FIELDS = ("issue_key", "issue_id", "issue_link")
REQUIRED = {"version", "id", "kind", "source", "actor", "happened_at", "data"}
OPTIONAL = {"project_id", "repository", "observed_at", "evidence", *ISSUE_FIELDS}
SOURCE = re.compile(r"[a-z][a-z0-9-]{0,39}")
TABLE = """CREATE TABLE IF NOT EXISTS received_updates(
    id TEXT PRIMARY KEY,digest TEXT NOT NULL,received REAL NOT NULL,seq INTEGER,
    project TEXT,reason TEXT,body TEXT)"""
INDEX = (
    "CREATE INDEX IF NOT EXISTS unmatched_updates ON received_updates(project,received) WHERE seq IS NULL"
)


class Unmatched(Error):
    """No single issue fits. Carries the issues that could have been meant."""

    def __init__(self, message: str, candidates: tuple[str, ...] = ()):
        super().__init__(message)
        self.candidates = list(candidates)


def available(db: sqlite3.Connection) -> bool:
    return bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='received_updates'").fetchone()
    )


def ensure_table(db: sqlite3.Connection) -> None:
    db.execute(TABLE)
    db.execute(INDEX)


def timestamp(value, field: str, now: float, precision: str = "seconds") -> str:
    """Return UTC text. A naive time or one in the future is never accepted."""
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        require(moment.utcoffset() is not None, f"Include a timezone in {field}.")
        moment = moment.astimezone(timezone.utc)
        seconds = moment.timestamp()
    except (AttributeError, TypeError, ValueError, OverflowError) as exc:
        raise Error(f"Expected an ISO 8601 {field} with a timezone.") from exc
    require(seconds <= now + CLOCK_SKEW, f"{field} is in the future. Check the system time.")
    return moment.isoformat(timespec=precision).replace("+00:00", "Z")


def utc(seconds: float) -> str:
    return (
        datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    )


def seconds(moment: str) -> float:
    return datetime.fromisoformat(moment.replace("Z", "+00:00")).timestamp()


def short(value, limit: int) -> bool:
    return policy.label(value) and len(value) <= limit


def addresses(values) -> list[str]:
    """Check the addresses that an issue on a server may carry, and drop repeats."""
    require(
        isinstance(values, list) and 1 <= len(values) <= MAX_ADDRESSES,
        f"Send 1 to {MAX_ADDRESSES} addresses. Nothing changed.",
    )
    for value in values:
        url = web_url(value) if short(value, 4096) else None
        require(
            url and (sources.item(value) or MERGE_PATH.fullmatch(urlsplit(url).path)),
            "Use the address of a pull request, a Jira item or a GitHub issue. Nothing changed.",
        )
    return list(dict.fromkeys(values))


def validate_data(kind: str, data) -> None:
    require(isinstance(data, dict), "Expected an object in data.")
    if kind == "note":
        require(
            data.keys() == {"text"} and isinstance(data["text"], str), "A note needs text and nothing else."
        )
    elif kind == "commit":
        require(
            {"commit"} <= data.keys() <= {"commit", "branch", "subject"} and is_commit(data["commit"]),
            "A commit needs its full hash and may include branch and subject.",
        )
        require(
            all(short(data[name], MAX_SUBJECT) for name in ("branch", "subject") if name in data),
            f"Use one printable line of up to {MAX_SUBJECT} characters for branch and subject.",
        )
    elif kind == "status":
        require(
            data.keys() == {"link", "status"}
            and short(data["link"], 4096)
            and sources.item(data["link"])
            and short(data["status"], MAX_STATUS),
            f"A status needs link, a Jira or GitHub item, and status, up to {MAX_STATUS} characters.",
        )
    elif kind == "source_check":
        require(
            data == {"result": "complete"}
            or (
                data.keys() == {"result", "reason"}
                and data["result"] == "failed"
                and short(data["reason"], MAX_SUBJECT)
            ),
            'A source check needs the result "complete", or "failed" with a reason.',
        )
    else:
        require(
            data.keys() == {"commit", "replaced_by"}
            and is_commit(data["commit"])
            and is_commit(data["replaced_by"])
            and data["commit"] != data["replaced_by"],
            "A replaced commit needs two different full hashes, commit and replaced_by.",
        )


def validate(document, now: float) -> dict:
    """Check one update and return it with normalized times and repository."""
    require(isinstance(document, dict), "Expected an update object.")
    require(
        type(document.get("version")) is int and document["version"] == VERSION,
        f"Unsupported update version. This client accepts version {VERSION}.",
    )
    missing = sorted(REQUIRED - document.keys())
    require(not missing, "Missing " + ", ".join(missing) + ".")
    unknown = document.keys() - REQUIRED - OPTIONAL
    require(not unknown, "Unknown field. Check the update format.")
    require(short(document["id"], 200), "Use a unique single-line id of up to 200 characters.")
    require(document["kind"] in KINDS, "Unknown kind. Use " + ", ".join(KINDS) + ".")
    require(
        isinstance(document["source"], str) and SOURCE.fullmatch(document["source"]),
        "Use a short lowercase source, such as person, assistant, git, github or jira.",
    )
    require(short(document["actor"], 100), "Use a single-line actor of up to 100 characters.")
    named = [name for name in (*ISSUE_FIELDS, "project_id", "repository") if name in document]
    require(
        all(short(document[name], 4096) for name in named),
        "Use single-line text for the project and issue.",
    )
    require(
        sum(name in document for name in ISSUE_FIELDS) <= 1,
        "Name the issue one way: key, ID or linked item.",
    )
    validate_data(document["kind"], document["data"])
    # A check is compared with the exact time an item was linked.
    precision = "auto" if document["kind"] == "source_check" else "seconds"
    update = dict(document, happened_at=timestamp(document["happened_at"], "happened_at", now, precision))
    update["observed_at"] = (
        timestamp(document["observed_at"], "observed_at", now) if "observed_at" in document else utc(now)
    )
    if "evidence" in document:
        url = document["evidence"]
        require(short(url, 4096) and web_url(url) == url, "Use an HTTP(S) URL for evidence.")
    if "repository" in document:
        update["repository"] = projects.normalize(document["repository"])
        require(update["repository"], "Use an SSH or HTTPS repository URL.")
    kind = update["kind"]
    require(not kind.startswith("commit") or "repository" in update, "A commit needs its repository.")
    if kind == "status":
        require("issue_key" in update, "A status needs issue_key. Run dailies sources --json.")
        require(
            sources.item(update["data"]["link"])[0] == update["source"],
            "The source of a status must match its link: jira or github.",
        )
    if kind == "source_check":
        require(update["source"] in sources.NAMES, "Use jira or github as the source of a check.")
        require(
            ("project_id" in update or "repository" in update)
            and not any(name in update for name in ISSUE_FIELDS),
            "A source check covers a project. Name it with project_id or repository, and no issue.",
        )
    privacy.screen(update, "update")
    return update


def identity(update: dict) -> str:
    """Identify commits and status changes by content, so two reporters cannot record one twice."""
    if update["kind"] == "note":
        return "id:" + update["id"]
    if update["kind"] == "status":
        data = update["data"]
        parts = (update["issue_key"], sources.item(data["link"])[1], update["happened_at"], data["status"])
        return "status:" + json.dumps(parts)
    return commit_identity(
        update["repository"], update["data"]["commit"], update["data"].get("replaced_by")
    )


def commit_identity(repository: str, commit: str, replaced_by: str | None = None) -> str:
    return ":".join(filter(None, ("commit", repository.casefold(), commit, replaced_by)))


def digest(update: dict) -> str:
    # A retry can observe the same change later.
    body = {name: value for name, value in update.items() if name != "observed_at"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def named_project(db: sqlite3.Connection, update: dict) -> str | None:
    names = []
    if uid := update.get("project_id"):
        row = (
            projects.available(db)
            and db.execute("SELECT name FROM project_registry WHERE id=?", (uid,)).fetchone()
        )
        require(row, "Unknown project_id. Run dailies project list --json.")
        names.append(row[0])
    if repository := update.get("repository"):
        row = projects.linked_project(db, repository)
        require(
            row,
            f"{repository} is not linked to a project. Link it with dailies project repo PROJECT --add.",
        )
        names.append(row[1])
    require(len(set(names)) < 2, "project_id and repository belong to different projects.")
    return names[0] if names else None


def by_id(db: sqlite3.Connection, uid: str) -> list[str]:
    first = (
        db.execute("SELECT first FROM issue_identities WHERE id=?", (uid,)).fetchone()
        if projects.available(db)
        else None
    )
    if first:
        return [row[0] for row in db.execute("SELECT feature FROM events WHERE seq=?", first)]
    # Issues created before stored IDs keep a value derived from their first event.
    source = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
    workspace = uuid.uuid5(uuid.NAMESPACE_URL, f"dailies:workspace:{source}")
    return [
        key
        for key, seq in db.execute("SELECT feature,min(seq) FROM events GROUP BY feature")
        if str(uuid.uuid5(workspace, f"issue:{seq}")) == uid and projects.issue_id(db, seq) is None
    ]


def by_link(db: sqlite3.Connection, link: str) -> list[str]:
    """Find issues that reference one Jira or GitHub item, in either GitHub spelling."""
    forms = {link.casefold()}
    if url := web_url(link, issue=True):
        forms.add(url.casefold())
    if match := re.fullmatch(r"https://github\.com/([\w.-]+/[\w.-]+)/issues/([0-9]+)", link, re.I):
        forms.add(f"{match[1]}#{match[2]}".casefold())
    found = set()
    # Narrow by text first. Only decode events that mention the item.
    where = " OR ".join("instr(lower(event),?)" for _ in forms)
    needles = [json.dumps(form)[1:-1] for form in forms]
    for key, raw in db.execute(f"SELECT feature,event FROM events WHERE {where}", needles):
        event = json.loads(raw)
        values = [*event.get("refs", []), event.get("attachment", {}).get("url", "")]
        if forms & {value.casefold() for value in values}:
            found.add(key)
    return sorted(found)


def resolve(db: sqlite3.Connection, update: dict) -> str:
    """Return the one issue an update belongs to. Never fall back to a likely match."""
    project = named_project(db, update)
    field = next((name for name in ISSUE_FIELDS if name in update), None)
    if not field:
        raise Unmatched("Name the issue with issue_key, issue_id or issue_link.")
    value = update[field]
    keys = [value] if field == "issue_key" else (by_id if field == "issue_id" else by_link)(db, value)
    owners = {}
    for key in keys:
        if row := db.execute("SELECT project FROM summaries WHERE feature=?", (key,)).fetchone():
            owners[key] = row[0]
    matches = tuple(key for key, owner in owners.items() if project in (None, owner))
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise Unmatched(f"{field} matches more than one issue: " + ", ".join(matches) + ".", matches)
    if owners:
        raise Unmatched(
            f"No matching issue in {project}. Found in another project: " + ", ".join(owners) + ".",
            tuple(owners),
        )
    raise Unmatched(f"Unknown {field} {value}. Run dailies list.")


def summary(update: dict) -> str:
    data = update["data"]
    if update["kind"] == "status":
        source, _, name = sources.item(data["link"])
        return f"{sources.NAMES[source]} {name} moved to {data['status']} · {update['actor']}"
    if update["kind"] == "commit_replaced":
        return f"Commit {data['commit'][:7]} replaced by {data['replaced_by'][:7]}"
    branch = f" on {data['branch']}" if "branch" in data else ""
    return f"Commit {data['commit'][:7]}{branch} · {data.get('subject', 'Subject not recorded')}"


def relabel(event: dict, item: dict) -> None:
    """Name an update in a dashboard entry instead of showing it as a plain record."""
    if event["kind"] != "record" or event.get("topic") != TOPIC:
        return
    if event["payload"]["kind"] == "status":
        item.update(label=sources.NAMES[event["payload"]["source"]], text=event["detail"])
    else:
        item.update(label="Commit", text=event["detail"].removeprefix("Commit "))


def append(store, key: str, update: dict, user: str) -> tuple[int, str]:
    """Add one event inside the caller's transaction. Reports never change task or delivery state."""
    feature = store.read(key)
    feature.origin, feature.stamp = f"{update['source']} · update", store.stamp
    # A late report keeps its own happened_at. The history stays in the order Dailies learned things.
    at = max(store.clock(), feature.events[-1]["at"])
    if update["kind"] == "note":
        text = "\n\n".join(filter(None, (update["data"]["text"], update.get("evidence"))))
        changes = feature.change("note", at, update["actor"], user, detail=text, markdown=True)
        changes[0].update(
            nonce=uuid.uuid4().hex,
            update={k: update[k] for k in ("id", "source", "happened_at", "observed_at")},
        )
    else:
        if update["kind"] == "status":
            # Checked under the writer lock, so a status never belongs to an issue without the link.
            sources.ensure_table(store.db)
            _, wanted, name = sources.item(update["data"]["link"])
            require(
                wanted in {row["identity"] for row in sources.linked(store.db, "feature", key)},
                f"{key} is not linked to {name}. Use dailies link {key} URL.",
            )
        payload = {k: v for k, v in update.items() if k not in ISSUE_FIELDS}
        changes = feature.change("record", at, update["actor"], user, topic=TOPIC, payload=payload)
        changes[0]["detail"] = summary(update)
        if update["kind"] == "status":
            changes[0]["source_item"] = wanted
        if update["kind"] == "commit_replaced":
            changes[0]["check_in"] = True
    return store.append(feature, changes), feature.project


def lookup(db: sqlite3.Connection, uid: str) -> dict | None:
    """Return a received update and the issue it went to, if any."""
    if not available(db):
        return None
    row = db.execute(
        """SELECT r.digest,r.seq,e.feature,s.project FROM received_updates r
           LEFT JOIN events e ON e.seq=r.seq LEFT JOIN summaries s ON s.feature=e.feature WHERE r.id=?""",
        (uid,),
    ).fetchone()
    return dict(zip(("digest", "seq", "issue", "project"), row, strict=True)) if row else None


def apply(store, document, user: str, *, hold: str | None = None, allow=None) -> dict:
    """Record one update once. With hold, keep an unmatched commit for its project instead of refusing.

    allow(db, update) can raise Error to refuse. It runs under the same write lock as the change, so
    nothing can move to another project in between.
    """
    now = store.clock()
    update = validate(document, now)
    if update["kind"] == "source_check":
        return apply_check(store, update, allow)
    uid, fingerprint = identity(update), digest(update)
    db = store.db
    with db:
        db.execute("BEGIN IMMEDIATE")
        if allow:
            allow(db, update)
        known = lookup(db, uid)
        if known and known["seq"] is not None:
            require(
                update["kind"] != "note" or known["digest"] == fingerprint,
                "This id was already used for a different update.",
            )
            return dict(
                result="already recorded", id=update["id"], project=known["project"], issue=known["issue"]
            )
        ensure_table(db)
        if hold:
            # named_project refuses a repository that was unlinked in the meantime.
            project = named_project(db, update)
            uid_project = projects.linked_project(db, update["repository"])[0]
            db.execute(
                "INSERT OR REPLACE INTO received_updates VALUES (?,?,?,NULL,?,?,?)",
                (uid, fingerprint, now, uid_project, hold, json.dumps(update)),
            )
            return dict(result="unmatched", id=update["id"], project=project, issue=None, reason=hold)
        key = resolve(db, update)
        if store.binding:
            bound_key, sid = store.binding
            # An update names its own actor, so match the session itself and not who reported.
            require(
                key == bound_key and sid in store.read(key).live_sessions.values(),
                "Update does not match this active assistant session.",
            )
        seq, project = append(store, key, update, user)
        db.execute(
            "INSERT OR REPLACE INTO received_updates VALUES (?,?,?,?,NULL,NULL,NULL)",
            (uid, fingerprint, now, seq),
        )
    return dict(result="recorded", id=update["id"], project=project, issue=key)


def apply_check(store, update: dict, allow=None) -> dict:
    """Remember that a source was checked. This adds nothing to any issue's history."""
    # A launched session can update one issue only, so it cannot vouch for a whole project.
    require(not store.binding, "Check a project outside a launched assistant session.")
    db = store.db
    with db:
        db.execute("BEGIN IMMEDIATE")
        if allow:
            allow(db, update)
        project = named_project(db, update)
        uid = db.execute("SELECT id FROM project_registry WHERE name=?", (project,)).fetchone()[0]
        changed = sources.record_check(db, update, uid, seconds(update["happened_at"]))
    result = "recorded" if changed else "already recorded"
    return dict(result=result, id=update["id"], project=project, issue=None)


def unmatched(db: sqlite3.Connection, project: str, limit: int) -> dict:
    """List commits that reached a project without an issue, newest first."""
    if not available(db):
        return dict(unmatched=[], unmatched_total=0)
    where = "FROM received_updates WHERE seq IS NULL AND project=? AND json_extract(body,'$.kind')='commit'"
    rows = db.execute(f"SELECT reason,body {where} ORDER BY received DESC,id LIMIT ?", (project, limit))
    items = []
    for reason, raw in rows:
        update = json.loads(raw)
        data = update["data"]
        items.append(
            dict(
                commit=data["commit"],
                repository=update["repository"],
                branch=data.get("branch"),
                subject=data.get("subject"),
                happened_at=update["happened_at"],
                reason=reason,
            )
        )
    return dict(
        unmatched=items, unmatched_total=db.execute(f"SELECT count(*) {where}", (project,)).fetchone()[0]
    )


def held_replacements(db: sqlite3.Connection, repository: str, commit: str) -> list[str]:
    """List the new hashes of a commit whose replacement was reported before the commit itself."""
    start = commit_identity(repository, commit) + ":"
    rows = db.execute(
        "SELECT body FROM received_updates WHERE seq IS NULL AND id>? AND id<? ORDER BY received,id",
        (start, start + "g"),  # A hash has only hexadecimal digits, which all sort before "g".
    )
    return [json.loads(row[0])["data"]["replaced_by"] for row in rows]


def discard(db: sqlite3.Connection, uid: str) -> None:
    """Drop an unmatched commit after Git replaced it."""
    with db:
        db.execute("DELETE FROM received_updates WHERE id=? AND seq IS NULL", (uid,))


def commits(events: list[dict]) -> list[dict]:
    """List an issue's current commits, newest first. Amended and rebased commits count once."""
    found, replaced = {}, set()
    for event in events:
        if event["kind"] != "record" or event.get("topic") != TOPIC:
            continue
        update = event["payload"]
        if update["kind"] == "status":
            continue
        data = update["data"]
        name = (update["repository"].casefold(), data["commit"])
        if update["kind"] == "commit_replaced":
            replaced.add(name)
        else:
            found[name] = dict(
                commit=data["commit"],
                repository=update["repository"],
                branch=data.get("branch"),
                subject=data.get("subject"),
                happened_at=update["happened_at"],
                actor=update["actor"],
                user=event.get("user") or "",
            )
    # Git times have whole seconds. Commits from the same second keep the order they arrived in.
    current = [row for name, row in reversed(found.items()) if name not in replaced]
    return sorted(current, key=lambda row: row["happened_at"], reverse=True)


def read_input(source: str | None) -> list:
    try:
        if source:
            with Path(source).expanduser().open("rb") as stream:
                raw = stream.read(MAX_INPUT + 1)
        else:
            raw = sys.stdin.buffer.read(MAX_INPUT + 1)
    except OSError as exc:
        raise Error("Cannot read the update file.") from exc
    require(len(raw) <= MAX_INPUT, "Send up to 256 KiB at a time.")
    try:
        document = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise Error("Expected one JSON update or a list of updates.") from exc
    batch = document if isinstance(document, list) else [document]
    require(1 <= len(batch) <= MAX_BATCH, f"Send 1–{MAX_BATCH} updates at a time.")
    return batch


def arguments(sub, clean) -> None:
    label = "Send updates as JSON from any person, assistant or tool"
    parser = sub.add_parser("post", help=label, description=label)
    parser.add_argument(
        "--from", dest="source", metavar="FILE", type=clean, help="read a file (default: standard input)"
    )
    parser.add_argument("--json", action="store_true")


def command(store, source: str | None, user: str, as_json: bool, path: str) -> int:
    """Report each update separately, so one mistake cannot lose the others."""
    from . import connected

    results = []
    try:
        batch = read_input(source)
    except Error as error:
        batch = []
        results.append(dict(result="refused", id=None, error=str(error)))
    for document in batch:
        try:
            results.append(connected.posted(path, document) or apply(store, document, user))
        except Error as error:
            uid = document.get("id") if isinstance(document, dict) else None
            row = dict(result="refused", id=uid if short(uid, 200) else None, error=str(error))
            if isinstance(error, Unmatched):
                row["candidates"] = error.candidates
            results.append(row)
    if as_json:
        print(json.dumps(dict(schema="dailies.post.v1", updates=results), ensure_ascii=False))
    else:
        for row in results:
            where = row.get("error") or f"{row['project']} · {row['issue'] or 'source check'}"
            print(f"{row['result'].capitalize()} · {where}")
    return int(any(row["result"] == "refused" for row in results))
