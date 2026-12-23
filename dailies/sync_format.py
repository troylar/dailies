"""The files team sync writes to a shared folder, and the checks before anything is read back.

Each database owns one directory, named by its permanent source ID:

    dailies-sync/<source>/manifest.json     who, when, and which files make up each project
    dailies-sync/<source>/<sha256>.json.gz  one part of one project, named by its own content

A part never changes after it is written. New content gets a new name, so files that arrive late or
out of order can never be mistaken for each other. The format carries no paths and no SQLite file.
"""

import gzip
import hashlib
import json
import math
import re
import uuid
import zlib
from io import BytesIO
from pathlib import Path

from . import milestones, policy, projects, sources
from .dependencies import LOCAL
from .team import SOURCE, read_regular
from .tracker import Error, require, web_url

SCHEMA = "dailies.sync.v1"
FOLDER = "dailies-sync"
MANIFEST = "manifest.json"
MAX_MANIFEST = 16 * 1024 * 1024
MAX_FILE = 32 * 1024 * 1024
MAX_CONTENT = 128 * 1024 * 1024
MAX_NAME = 60
FILE = re.compile(r"[0-9a-f]{64}\.json\.gz")
# Terminal control characters, broken text and characters that reorder what a reader sees.
UNSAFE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
TEXT, NUMBER, MAYBE = (str,), (int, float), (type(None),)
# Tables beside the event history. Each column lists the types a received value may have.
TABLES = {
    "decisions": dict(
        id=TEXT,
        feature=TEXT,
        created=NUMBER,
        actor=TEXT,
        origin=TEXT + MAYBE,
        body=TEXT + MAYBE,
        previous=TEXT + MAYBE,
    ),
    "messages": dict(
        id=TEXT,
        feature=TEXT,
        root=TEXT,
        parent=TEXT + MAYBE,
        author=TEXT,
        origin=TEXT + MAYBE,
        created=NUMBER,
        title=TEXT + MAYBE,
        body=TEXT,
        task=(int,) + MAYBE,
        file=TEXT + MAYBE,
        closed=(int,),
    ),
    "message_changes": dict(
        message=TEXT,
        revision=(int,),
        body=TEXT,
        reason=TEXT,
        author=TEXT,
        origin=TEXT + MAYBE,
        created=NUMBER,
    ),
}
KINDS = ("project", "events", *TABLES)


class Waiting(Error):
    """A file is not here yet, or not completely. The folder service can still deliver it."""


class AnyTask:
    """Milestone plans are checked for shape. Their tasks can belong to an issue that was not received."""

    def __iter__(self):
        return iter(())

    def __contains__(self, _):
        return True


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def encode_part(project: str, kind: str, number: int, rows: list) -> bytes:
    document = dict(schema=SCHEMA, project=project, kind=kind, number=number, rows=rows)
    return gzip.compress(json.dumps(document, separators=(",", ":")).encode(), 6, mtime=0)


def encode_manifest(body: dict) -> bytes:
    text = json.dumps(body, separators=(",", ":"), sort_keys=True)
    return json.dumps(
        dict(body=body, sha256=sha256(text.encode())), separators=(",", ":"), sort_keys=True
    ).encode()


def number(value) -> bool:
    return type(value) in NUMBER and math.isfinite(value) and 0 <= value < 10**11


def count(value) -> bool:
    return type(value) is int and 0 <= value < 2**53


def permanent_id(value) -> bool:
    return isinstance(value, str) and bool(SOURCE.fullmatch(value))


def name(value) -> bool:
    return policy.label(value) and len(value) <= MAX_NAME and not UNSAFE.search(value)


def safe(value) -> bool:
    """Check all text in a decoded JSON value without recursion."""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            if UNSAFE.search(item):
                return False
        elif isinstance(item, dict):
            stack.extend(item)
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return True


def decode(raw: bytes):
    try:
        return json.loads(raw, object_pairs_hook=policy.unique_object)
    except (ValueError, RecursionError) as exc:
        raise Error("Not a complete sync file.") from exc


def parse_manifest(raw: bytes, source: str) -> dict:
    """Return one person's checked manifest. The directory name must match its content."""
    document = decode(raw)
    require(isinstance(document, dict) and document.keys() == {"body", "sha256"}, "Not a sync manifest.")
    body = document["body"]
    require(isinstance(body, dict), "Not a sync manifest.")
    text = json.dumps(body, separators=(",", ":"), sort_keys=True)
    require(document["sha256"] == sha256(text.encode()), "The manifest was changed or is incomplete.")
    require(body.get("schema") == SCHEMA, "Written by a different version of Dailies. Update Dailies.")
    require(
        body.keys() == {"schema", "source", "name", "epoch", "revision", "at", "projects"}
        and body["source"] == source
        and name(body["name"])
        and permanent_id(body["epoch"])
        and count(body["revision"])
        and number(body["at"])
        and isinstance(body["projects"], list),
        "Unexpected content in the manifest.",
    )
    seen, names = set(), set()
    for project in body["projects"]:
        require(
            isinstance(project, dict)
            and project.keys() == {"id", "name", "parts"}
            and permanent_id(project["id"])
            and policy.label(project["name"])
            and safe(project["name"])
            and project["id"] not in seen
            and project["name"] not in names
            and isinstance(project["parts"], list),
            "Unexpected project in the manifest.",
        )
        seen.add(project["id"])
        names.add(project["name"])
        slots = set()
        for part in project["parts"]:
            require(
                isinstance(part, list)
                and len(part) == 4
                and part[0] in KINDS
                and count(part[1])
                and isinstance(part[2], str)
                and FILE.fullmatch(part[2] + ".json.gz")
                and count(part[3])
                and (part[0], part[1]) not in slots,
                "Unexpected file in the manifest.",
            )
            slots.add((part[0], part[1]))
    return body


def read_part(directory: Path, project: str, part: list) -> list:
    """Read one part. Raise Waiting until every byte has arrived, and Error if the content is wrong."""
    kind, position, digest, size = part
    require(size <= MAX_FILE, "File too large.")
    try:
        raw = read_regular(directory / f"{digest}.json.gz", MAX_FILE)
    except OSError as exc:
        raise Waiting("Not delivered yet.") from exc
    if len(raw) < size:
        raise Waiting("Not completely delivered yet.")
    require(sha256(raw) == digest, "Damaged or changed by hand.")
    try:
        with gzip.GzipFile(fileobj=BytesIO(raw)) as stream:
            text = stream.read(MAX_CONTENT + 1)
    except (OSError, EOFError, zlib.error) as exc:
        raise Error("Not a complete sync file.") from exc
    require(len(text) <= MAX_CONTENT, "File too large.")
    document = decode(text)
    require(
        isinstance(document, dict)
        and document.keys() == {"schema", "project", "kind", "number", "rows"}
        and (document["schema"], document["project"], document["kind"], document["number"])
        == (SCHEMA, project, kind, position)
        and isinstance(document["rows"], list),
        "Unexpected content in a sync file.",
    )
    return document["rows"]


def local_path(value) -> bool:
    return isinstance(value, str) and bool(re.match(r"[/~\\.]|[A-Za-z]:[\\/]|file:", value))


def outgoing(event: dict, visible) -> dict:
    """Copy one event without checkout paths and without references to issues that do not sync."""
    event = dict(event)
    if event["kind"] == "session":
        event.pop("worktree", None)
        if local_path(event.get("repo")):
            del event["repo"]
    if event["kind"] == "parent" and event["parent"] and not visible(event["parent"]):
        event.update(parent=None, detail="Under an issue that is not synced")
    if event.get("dependency"):
        for field in ("payload", "dependency_tasks"):
            if field in event:
                event[field] = {
                    ref: value
                    for ref, value in event[field].items()
                    if not ref.startswith(LOCAL) or visible(ref.removeprefix(LOCAL))
                }
    return event


def check_event(row) -> tuple[int, str, dict, str | None]:
    """Check one received history entry. Replaying the issue decides whether the entries fit together."""
    require(isinstance(row, list) and len(row) == 4, "Unexpected history entry.")
    seq, key, event, issue = row
    require(
        count(seq)
        and seq
        and policy.label(key)
        and isinstance(event, dict)
        and isinstance(event.get("kind"), str)
        and number(event.get("at"))
        and isinstance(event.get("actor"), str)
        and isinstance(event.get("user") or "", str)
        and (issue is None or permanent_id(issue))
        and safe([key, event]),
        "Unexpected history entry.",
    )
    if attachment := event.get("attachment"):
        require(
            isinstance(attachment, dict)
            and isinstance(attachment.get("url"), str)
            and web_url(attachment["url"]),
            "Unexpected link.",
        )
    return seq, key, event, issue


def check_record(kind: str, row) -> list:
    """Check one decision or discussion row."""
    columns = TABLES[kind]
    require(
        isinstance(row, list)
        and len(row) == len(columns)
        and all(type(value) in types for value, types in zip(row, columns.values(), strict=True))
        and all(number(value) for value in row if type(value) in NUMBER)
        and safe(row),
        "Unexpected decision or discussion.",
    )
    return row


def check_project(rows: list, title: str) -> dict:
    """Check a project's own record: its repositories, milestone plans and last source checks."""
    require(
        len(rows) == 1
        and isinstance(rows[0], dict)
        and rows[0].keys() == {"created", "repositories", "plans", "checks"}
        and number(rows[0]["created"])
        and all(isinstance(rows[0][field], list) for field in ("repositories", "plans", "checks"))
        and safe(rows[0]),
        "Unexpected project record.",
    )
    record = rows[0]
    for row in record["repositories"]:
        require(
            isinstance(row, list)
            and len(row) == 3
            and isinstance(row[0], str)
            and projects.normalize(row[0]) == row[0]
            and number(row[1])
            and isinstance(row[2], str),
            "Unexpected repository.",
        )
    for row in record["plans"]:
        require(
            isinstance(row, list)
            and len(row) == 8
            and count(row[0])
            and isinstance(row[1], str)
            and number(row[3])
            and isinstance(row[4], str)
            and isinstance(row[5], str)
            and (row[6] is None or number(row[6]))
            and (row[7] is None or isinstance(row[7], str)),
            "Unexpected milestone plan.",
        )
        milestones.validate(dict(version=1, project=title, milestones=row[2]), title, AnyTask())
    for row in record["checks"]:
        require(
            isinstance(row, list)
            and len(row) == 4
            and isinstance(row[0], str)
            and row[0] in sources.NAMES
            and all(value is None or number(value) for value in row[1:3])
            and (row[3] is None or isinstance(row[3], str)),
            "Unexpected source check.",
        )
    return record


def new_id() -> str:
    return str(uuid.uuid4())
