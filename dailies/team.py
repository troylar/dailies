"""Versioned summaries exchanged through a synchronized folder."""

import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path
from threading import Lock

from . import policy, privacy, reports, roadmap, sharing
from .tracker import require

MAX_BYTES = 16 * 1024 * 1024
MAX_SOURCES = 500
STALE = 24 * 3600
SOURCE = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
GITHUB = re.compile(
    r"(?:https://github\.com/)?([\w.-]+/[\w.-]+)(?:/issues/|#)([1-9]\d*)/?", re.I | re.ASCII
)
JIRA = re.compile(
    r"https://([a-z0-9.-]+(?::\d+)?)((?:/[\w.~-]+)*)/browse/([a-z][a-z0-9_]*-[1-9]\d*)/?", re.I | re.ASCII
)
SHARED = re.compile(r"dailies:[a-zA-Z0-9_.-]{1,96}")
FIELDS = {
    "key",
    "project",
    "title",
    "done",
    "total",
    "status",
    "updated",
    "parent",
    "refs",
    "working",
    "blockers",
    "pr_updated",
    "review_updated",
}


def reference(value):
    """Only share recognized, fully qualified tracker references or explicit team keys."""
    if SHARED.fullmatch(value):
        return value
    github = GITHUB.fullmatch(value)
    if github and (value.lower().startswith("https://github.com/") or "#" in value):
        return f"https://github.com/{github[1].lower()}/issues/{github[2]}"
    jira = JIRA.fullmatch(value)
    if jira:
        return f"https://{jira[1].lower()}{jira[2]}/browse/{jira[3].upper()}"
    return None


def encoded(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(obj):
    return hashlib.sha256(encoded(obj)).hexdigest()


def summary(row, selected):
    refs = {reference(ref) for ref in row["refs"]}
    return dict(
        key=row["key"],
        project=row["project"],
        title=row["title"],
        done=row["done"],
        total=row["total"],
        status=row["status"],
        updated=row["updated"],
        pr_updated=max((pr["updated"] for pr in row["prs"]), default=None),
        review_updated=max(
            (check["at"] for pr in row["prs"] for check in pr.get("checks", {}).values()), default=None
        ),
        parent=row.get("parent") if row.get("parent") in selected else None,
        refs=sorted(ref for ref in refs if ref),
        working=row["working"][:3],
        blockers=len(row["blocked"]) + int(bool(row["delivery"]["waiting"])),
    )


def label(value):
    return policy.label(value) and len(value) <= 1024


def valid_time(value):
    return type(value) in (int, float) and 0 <= value < 253402300800


def validate(doc):
    require(
        isinstance(doc, dict)
        and set(doc) == {"version", "source", "owner", "revision", "published", "issues"}
        and type(doc["version"]) is int
        and doc["version"] in (1, 2)
        and label(doc["source"])
        and SOURCE.fullmatch(doc["source"])
        and label(doc["owner"])
        and type(doc["revision"]) is int
        and 0 < doc["revision"] < 2**53
        and valid_time(doc["published"])
        and isinstance(doc["issues"], list),
        "Invalid team snapshot.",
    )
    keys = set()
    for row in doc["issues"]:
        require(
            isinstance(row, dict)
            and (
                set(row) == FIELDS
                if doc["version"] == 1
                else set(row) == FIELDS | {"roadmap"} and roadmap.valid(row["roadmap"])
            )
            and all(label(row[k]) for k in ("key", "title", "project", "status"))
            and (row["parent"] is None or label(row["parent"]))
            and valid_time(row["updated"])
            and all(row[k] is None or valid_time(row[k]) for k in ("pr_updated", "review_updated"))
            and row["key"] not in keys
            and all(type(row[k]) is int and 0 <= row[k] <= 10**9 for k in ("done", "total", "blockers"))
            and row["done"] <= row["total"]
            and isinstance(row["working"], list)
            and all(map(label, row["working"]))
            and isinstance(row["refs"], list)
            and all(label(ref) and reference(ref) == ref for ref in row["refs"]),
            "Invalid team issue.",
        )
        keys.add(row["key"])
    require(
        all(row["parent"] is None or row["parent"] in keys for row in doc["issues"]),
        "Unknown parent in snapshot.",
    )


def publish(store, folder, projects, owner, include_roadmap=False):
    """Serialize publication and keep the preceding generation for incomplete syncs."""
    folder = Path(folder).expanduser()
    require(folder.is_dir(), "Choose an existing shared folder.")
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        sharing.permit(store)
        metadata = dict(store.db.execute("SELECT key,value FROM metadata"))
        source = metadata["source"]
        revision = int(metadata.get("team_revision", 0)) + 1
        for existing in folder.glob(f"dailies-{source}-*.json"):
            try:
                prior = read_file(existing)
            except (OSError, ValueError, RecursionError):
                continue
            require(
                prior["revision"] < revision,
                "A newer copy of this tracker has published here. Check the original database.",
            )
        rows = {}
        store.refresh(rows, projects=projects)
        require(
            projects and set(projects) == {r["project"] for r in rows.values()},
            "Choose existing projects with --project.",
        )
        now = store.clock()
        doc = dict(
            version=2 if include_roadmap else 1,
            source=source,
            owner=owner,
            revision=revision,
            published=now,
            issues=[summary(row, rows) for row in reports.choose(rows, False, now)],
        )
        if include_roadmap:
            for issue in doc["issues"]:
                issue["roadmap"] = roadmap.public(rows[issue["key"]].get("roadmap", {}))
        privacy.screen(doc, "team snapshot")
        validate(doc)
        payload = encoded(dict(snapshot=doc, sha256=digest(doc)))
        require(len(payload) <= MAX_BYTES, "Snapshot exceeds 16 MiB. Publish a smaller project scope.")
        target = folder / f"dailies-{source}-{revision % 2}.json"
        store.db.execute("INSERT OR REPLACE INTO metadata VALUES ('team_revision',?)", (str(revision),))
        with tempfile.NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
                stream.close()
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
    return dict(source=source, revision=revision, file=str(target), issues=len(rows))


def read_file(path):
    expected = path.lstat()
    require(stat.S_ISREG(expected.st_mode), "Expected a regular snapshot file.")
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        require(
            stat.S_ISREG(opened.st_mode) and os.path.samestat(expected, opened),
            "Snapshot changed before it could be opened.",
        )
        raw = stream.read(MAX_BYTES + 1)
    require(len(raw) <= MAX_BYTES, "Team snapshot too large.")
    bundle = json.loads(raw, object_pairs_hook=policy.unique_object)
    require(isinstance(bundle, dict) and set(bundle) == {"snapshot", "sha256"}, "Incomplete snapshot.")
    doc = bundle["snapshot"]
    validate(doc)
    require(
        path.name.startswith(f"dailies-{doc['source']}-") and digest(doc) == bundle["sha256"],
        "Snapshot identity or checksum mismatch.",
    )
    return doc


class Folder:
    """Keep the last verified revision while a sync client replaces or delays files."""

    def __init__(self, path):
        self.path = Path(path).expanduser()
        self.lock = Lock()
        self.signature = None
        self.files = {}
        self.latest = {}
        self.warnings = []

    def read(self, now):
        with self.lock:
            try:
                require(self.path.is_dir(), "Folder unavailable.")
                paths = sorted(self.path.glob("dailies-*.json"))
                require(len(paths) <= 3 * MAX_SOURCES, "Too many snapshot files.")
                signature = tuple(
                    (p.name, s.st_dev, s.st_ino, s.st_mode, s.st_ctime_ns, s.st_mtime_ns, s.st_size)
                    for p in paths
                    for s in [p.lstat()]
                )
            except (OSError, ValueError):
                return list(self.latest.values()), ["Shared folder unavailable. Showing previous reports."]
            if signature != self.signature:
                self._refresh(paths, signature, now)
                self.signature = signature if len(self.files) == len(paths) else None
            return list(self.latest.values()), self.warnings.copy()

    def _refresh(self, paths, signature, now):
        warnings = []
        incoming = {}
        current = {}
        for path, stamp in zip(paths, signature, strict=True):
            try:
                doc = self.files.get(stamp) or read_file(path)
                require(doc["published"] <= now + 300, "Check publisher clock.")
            except (OSError, ValueError, RecursionError):
                warnings.append(f"Incomplete or invalid snapshot · {path.name}")
                continue
            current[stamp] = doc
            source = doc["source"]
            incoming.setdefault(source, {}).setdefault(doc["revision"], []).append(doc)
        self.files = current
        for source, versions in incoming.items():
            top = max(versions)
            previous = self.latest.get(source)
            if previous:
                versions.setdefault(previous["revision"], []).append(previous)
            # A higher revision cannot settle an earlier split between two copies.
            conflict = min(
                (n for n, copies in versions.items() if any(doc != copies[0] for doc in copies[1:])),
                default=None,
            )
            if conflict is not None:
                warnings.append(
                    f"Conflicting snapshots · {source} · revision {conflict} and later withheld"
                )
                earlier = max((n for n in versions if n < conflict), default=None)
                if earlier is None:
                    self.latest.pop(source, None)
                else:
                    self.latest[source] = versions[earlier][0]
            elif previous and previous["revision"] > top:
                warnings.append(
                    f"Delayed snapshot · {previous['owner']} · keeping revision {previous['revision']}"
                )
            else:
                self.latest[source] = versions[top][0]
        for source in self.latest.keys() - incoming.keys():
            warnings.append(f"Missing snapshot · {self.latest[source]['owner']} · showing previous report")
        self.warnings = warnings
