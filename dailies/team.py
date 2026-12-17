"""Versioned summaries exchanged through a synchronized folder."""

import hashlib
import json
import os
import re
import sqlite3
import stat
import tempfile
from pathlib import Path
from threading import RLock

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import policy, privacy, reports, roadmap, sharing, team_blocks, team_checkpoints, team_crypto, vault
from .tracker import Error, require

MAX_BYTES = 16 * 1024 * 1024
MAX_SOURCES = 500
MAX_TRUST = 128 * 1024
EXCHANGE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
SIGNING_DOMAIN = b"dailies.team.snapshot.v1\0"
STALE = 24 * 3600
SOURCE = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")
SNAPSHOT_SOURCE = re.compile(rf"dailies-({SOURCE.pattern})-")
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


def signed_scope(exchange, doc):
    return SIGNING_DOMAIN + encoded([exchange, doc])


def check_signature(bundle, exchange, public):
    require(
        set(bundle) == {"snapshot", "sha256", "exchange", "signature"}
        and bundle["exchange"] == exchange
        and isinstance(bundle["signature"], str)
        and re.fullmatch("[0-9a-f]{128}", bundle["signature"]),
        "Expected a signed snapshot for this exchange.",
    )
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(
            bytes.fromhex(bundle["signature"]), signed_scope(exchange, bundle["snapshot"])
        )
    except InvalidSignature as exc:
        raise Error("Team snapshot signature failed.") from exc


def authorized(doc, record):
    return (
        record is not None
        and doc["owner"] == record["owner"]
        and all(row["project"] in record["projects"] for row in doc["issues"])
    )


def check_publisher(bundle, trust):
    doc = bundle["snapshot"]
    record = trust["publishers"].get(doc["source"])
    require(authorized(doc, record), "Team snapshot is outside its trusted publisher scope.")
    check_signature(bundle, trust["exchange"], bytes.fromhex(record["public_key"]))


def outside_shared(path, folder, message):
    require(
        not path.absolute().is_relative_to(folder.absolute())
        and not path.resolve().is_relative_to(folder.resolve()),
        message,
    )


def trust_file(path, folder, cached=(None, None)):
    outside_shared(path, folder, "Keep the trust file outside the shared folder.")
    raw = read_regular(path, MAX_TRUST)
    if raw == cached[0]:
        return cached
    try:
        trust = policy.load_yaml(raw.decode("utf-8"))
    except (UnicodeError, policy.ConfigError, OverflowError) as exc:
        raise Error("Invalid team trust YAML.") from exc
    require(
        isinstance(trust, dict)
        and set(trust) == {"version", "exchange", "publishers"}
        and type(trust["version"]) is int
        and trust["version"] == 1
        and isinstance(trust["exchange"], str)
        and EXCHANGE.fullmatch(trust["exchange"])
        and isinstance(trust["publishers"], dict)
        and len(trust["publishers"]) <= MAX_SOURCES,
        "Invalid team trust file.",
    )
    for source, record in trust["publishers"].items():
        require(
            SOURCE.fullmatch(source)
            and isinstance(record, dict)
            and set(record) == {"public_key", "owner", "projects", "minimum_revision"}
            and isinstance(record["public_key"], str)
            and re.fullmatch("[0-9a-f]{64}", record["public_key"])
            and label(record["owner"])
            and policy.sequence(record["projects"])
            and type(record["minimum_revision"]) is int
            and 0 < record["minimum_revision"] < 2**53,
            "Invalid trusted team publisher.",
        )
        record["projects"] = frozenset(record["projects"])
    return raw, trust


def _reserve_revision(store, revision: int, marker: str | None, generation: int) -> None:
    """Make a revision durable before exposing its file, then reclaim the writer lock."""
    db = store.db
    version = db.execute("PRAGMA data_version").fetchone()[0]
    db.execute("INSERT OR REPLACE INTO metadata VALUES ('team_revision',?)", (str(revision),))
    if marker:
        db.execute("INSERT OR IGNORE INTO metadata VALUES (?, '1')", (marker,))
    db.commit()
    db.execute("BEGIN IMMEDIATE")
    sharing.permit(store, generation)
    require(
        db.execute("PRAGMA data_version").fetchone()[0] == version,
        "Tracker changed while preparing the snapshot. Retry publication.",
    )


def publish(
    store,
    folder,
    projects,
    owner,
    include_roadmap=False,
    *,
    exchange=None,
    signing_key=None,
    recipients=None,
):
    """Serialize publication and keep the preceding generation for incomplete syncs."""
    from .kits import sealing_key

    folder = Path(folder).expanduser()
    require(bool(exchange) == bool(signing_key), "Use --exchange and --signing-key together.")
    require(not exchange or EXCHANGE.fullmatch(exchange), "Choose a lowercase exchange name.")
    require(not recipients or signing_key, "Encrypted snapshots require --exchange and --signing-key.")
    key = None
    encryption = None
    if recipients:
        recipient_path = Path(recipients).expanduser()
        outside_shared(recipient_path, folder, "Keep the recipient list outside the shared folder.")
        encryption = team_crypto.recipient_list(recipient_path)
    if signing_key:
        key_path = Path(signing_key).expanduser()
        outside_shared(key_path, folder, "Keep the signing key outside the shared folder.")
        key = sealing_key(key_path)

    def own_signature(bundle):
        check_signature(bundle, exchange, key.public_key().public_bytes_raw())

    require(folder.is_dir(), "Choose an existing shared folder.")
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        generation = sharing.permit(store)
        if encryption:
            for recipient in encryption[1]:
                team_blocks.permit(store.db, recipient)
        # Keep unrelated recipient blocks and receiver records out of the publication path.
        encryption_marker = "team_encrypted:" + digest(str(folder.resolve()))
        metadata = dict(
            store.db.execute(
                "SELECT key,value FROM metadata WHERE key IN ('source','team_revision',?)",
                (encryption_marker,),
            )
        )
        source = metadata["source"]
        revision = int(metadata.get("team_revision", 0)) + 1
        require(
            encryption or encryption_marker not in metadata, "Use --recipients in this encrypted folder."
        )
        newest = 0
        # Path.glob can suppress scan failures, which would make a stale
        # publisher mistake an unavailable folder for an empty one.
        try:
            paths = [p for p in folder.iterdir() if p.match(f"dailies-{source}-*.json")]
        except OSError as exc:
            raise Error("Cannot list team snapshots. Check folder access before retrying.") from exc
        for existing in paths:
            try:
                prior = read_bundle(existing)
            except (OSError, Error) as exc:
                raise Error("Cannot read a prior snapshot. Check folder sync before retrying.") from exc
            except (ValueError, RecursionError):
                continue
            if isinstance(prior, dict) and prior.get("format") == team_crypto.FORMAT:
                require(encryption, "Use --recipients in this encrypted folder.")
                header = team_crypto.verify(prior, exchange, {source: key.public_key().public_bytes_raw()})
                prior_revision = header.revision
            else:
                try:
                    prior_revision = verify_bundle(existing, prior, own_signature if key else None)[
                        "revision"
                    ]
                except (ValueError, RecursionError):
                    continue
            require(
                prior_revision < revision,
                "A newer copy of this tracker has published here. Check the original database.",
            )
            newest = max(newest, prior_revision)
        # Failed attempts and publications to other folders can leave gaps.
        # Preserve the previous valid slot while retaining revision parity.
        if newest and revision % 2 == newest % 2:
            revision += 1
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
        bundle = dict(snapshot=doc, sha256=digest(doc))
        if key:
            bundle.update(exchange=exchange, signature=key.sign(signed_scope(exchange, doc)).hex())
        payload = encoded(team_crypto.seal(bundle, key, encryption) if encryption else bundle)
        require(len(payload) <= MAX_BYTES, "Snapshot exceeds 16 MiB. Publish a smaller project scope.")
        target = folder / f"dailies-{source}-{revision % 2}.json"
        _reserve_revision(store, revision, encryption_marker if encryption else None, generation)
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


def read_regular(path, limit):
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
        raw = stream.read(limit + 1)
    require(len(raw) <= limit, "Team exchange file too large.")
    return raw


def read_bundle(path):
    return json.loads(read_regular(path, MAX_BYTES), object_pairs_hook=policy.unique_object)


def read_file(path, verify=None):
    return verify_bundle(path, read_bundle(path), verify)


def verify_bundle(path, bundle, verify):
    require(isinstance(bundle, dict) and "snapshot" in bundle, "Incomplete snapshot.")
    if verify is None:
        require(set(bundle) == {"snapshot", "sha256"}, "Incomplete snapshot or trusted mode required.")
    else:
        require("sha256" in bundle, "Incomplete snapshot.")
    doc = bundle["snapshot"]
    validate(doc)
    require(
        path.name.startswith(f"dailies-{doc['source']}-") and digest(doc) == bundle["sha256"],
        "Snapshot identity or checksum mismatch.",
    )
    if verify:
        verify(bundle)
    return doc


class Folder:
    """Keep the last verified revision while a sync client replaces or delays files."""

    def __init__(self, path, trust=None, recipient_key=None, workspace=None):
        self.path = Path(path).expanduser()
        self.trust_path = Path(trust).expanduser() if trust else None
        self.recipient = None
        if recipient_key:
            require(trust, "Use --recipient-key with --team-trust.")
            key_path = Path(recipient_key).expanduser()
            outside_shared(key_path, self.path, "Keep the recipient key outside the shared folder.")
            self.recipient = team_crypto.recipient_key(key_path)
        self.workspace = None
        if workspace and trust:
            candidate = Path(workspace).expanduser()
            outside_shared(candidate, self.path, "Keep the receiving workspace outside the shared folder.")
            self.workspace = candidate
        self.workspace_seen = False
        self.checkpoints = {}
        self.conflicts = {}
        self.publisher_keys = {}
        self.excluded = {}
        self.trust = None
        self.configured = None
        self.trust_bytes = None
        self.lock = RLock()
        self.signature = None
        self.files = {}
        self.latest = {}
        self.warnings = []
        self.blocked = set()
        self.retirement_warnings = []

    def _apply_trust(self, trust):
        if trust == self.trust:
            return
        publisher_keys = {
            source: bytes.fromhex(record["public_key"]) for source, record in trust["publishers"].items()
        }
        if self.trust and self.trust["exchange"] == trust["exchange"]:
            old, new = self.trust["publishers"], trust["publishers"]
            self.latest = {
                source: doc
                for source, doc in self.latest.items()
                if authorized(doc, new.get(source))
                and doc["revision"] >= new[source]["minimum_revision"]
                and old[source]["public_key"] == new[source]["public_key"]
            }
            self.excluded = {
                source: revision
                for source, revision in self.excluded.items()
                if self.publisher_keys[source] == publisher_keys.get(source)
            }
        else:
            self.latest.clear()
            self.excluded.clear()
        self.publisher_keys = publisher_keys
        self.signature = None
        self.conflicts.clear()
        self.files.clear()
        self.trust = trust

    def checkpoint_namespace(self):
        return team_checkpoints.namespace(
            self.configured["exchange"], self.recipient[2] if self.recipient else None
        )

    def _checkpoint_decision(self, doc):
        point = self.checkpoints.get(doc["source"])
        if point is None or doc["revision"] > point[0]:
            return "accept"
        if doc["revision"] < point[0] or point[1] is None:
            return "withhold"
        return "accept" if digest(doc) == point[1] else "conflict"

    def _update_checkpoints(self):
        points, blocked = {}, set()
        if self.workspace is not None and (self.workspace_seen or self.workspace.exists()):
            self.workspace_seen = True
            points, blocked = team_checkpoints.receiver_policy(
                self.workspace, self.checkpoint_namespace(), self.configured
            )
        allowed = {
            source: entry
            for source, entry in self.configured["publishers"].items()
            if source not in blocked
        }
        self._apply_trust(dict(self.configured, publishers=allowed))
        self.blocked = blocked
        self.retirement_warnings = (
            ["A retired publisher is listed. Update the local trust file."] if blocked else []
        )
        if points == self.checkpoints:
            return
        self.checkpoints = points
        self.latest = {
            source: doc for source, doc in self.latest.items() if self._checkpoint_decision(doc) == "accept"
        }
        self.signature = None

    def checkpoint(self, now):
        with self.lock:
            return self._checkpoint(now)

    def _checkpoint(self, now):
        require(
            self.workspace is not None and self.workspace.exists(),
            "Select an existing receiving workspace. Check dailies info.",
        )
        docs, warnings = self.read(now)
        require(self.trust and not self.checkpoint_error, "Review the receiving trust file and workspace.")
        candidates = {doc["source"]: (doc["revision"], digest(doc)) for doc in docs}
        for observations in (self.excluded, self.conflicts):
            for source, revision in observations.items():
                point = (revision, None)
                candidates[source] = team_checkpoints.advance(candidates.get(source), point)
        recorded = team_checkpoints.record(
            self.workspace, self.checkpoint_namespace(), candidates, trust=self.trust
        )
        return {"observed": len(candidates), "recorded": recorded, "warnings": warnings}

    def read(self, now):
        with self.lock:
            self.checkpoint_error = False
            if self.trust_path:
                try:
                    self.trust_bytes, self.configured = trust_file(
                        self.trust_path, self.path, (self.trust_bytes, self.configured)
                    )
                except (OSError, ValueError, RecursionError):
                    self.checkpoint_error = True
                    return [], ["Team trust file unavailable or invalid. Reports withheld."]
                try:
                    self._update_checkpoints()
                except (OSError, sqlite3.Error, vault.driver().Error, ValueError):
                    self.checkpoint_error = True
                    return [], [
                        "Team checkpoints unavailable or invalid. Check local retirement records too. Reports withheld."
                    ]
            try:
                require(self.path.is_dir(), "Folder unavailable.")
                paths = sorted(self.path.glob("dailies-*.json"))
                require(len(paths) <= 3 * MAX_SOURCES, "Too many snapshot files.")
                # Skip known retired filenames before opening files. The effective
                # trust map independently enforces this for every verified report.
                if self.blocked:
                    paths = [
                        path
                        for path in paths
                        if not (match := SNAPSHOT_SOURCE.match(path.name)) or match[1] not in self.blocked
                    ]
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
            return list(self.latest.values()), self.retirement_warnings + self.warnings

    def _verify(self, bundle):
        check_publisher(bundle, self.trust)

    def _read_encrypted(self, path):
        envelope = read_bundle(path)
        header = team_crypto.verify(envelope, self.trust["exchange"], self.publisher_keys)
        require(
            path.name.startswith(f"dailies-{header.source}-"), "Encrypted team snapshot filename mismatch."
        )
        opened = team_crypto.open_bundle(envelope, header, self.recipient, MAX_BYTES)
        if opened is None:
            return header
        return verify_bundle(path, opened, self._verify)

    def _refresh(self, paths, signature, now):
        warnings = []
        incoming = {}
        below_checkpoint = set()
        self.conflicts = {}
        current = {}
        for path, stamp in zip(paths, signature, strict=True):
            try:
                doc = self.files.get(stamp)
                if doc is None:
                    doc = (
                        self._read_encrypted(path)
                        if self.recipient
                        else read_file(path, self._verify if self.trust else None)
                    )
                if isinstance(doc, team_crypto.PublisherHeader):
                    current[stamp] = doc
                    self.excluded[doc.source] = max(self.excluded.get(doc.source, 0), doc.revision)
                    continue
                require(doc["published"] <= now + 300, "Check publisher clock.")
            except (OSError, ValueError, RecursionError):
                warnings.append(f"Incomplete or invalid snapshot · {path.name}")
                continue
            current[stamp] = doc
            source = doc["source"]
            decision = self._checkpoint_decision(doc)
            if decision == "conflict":
                self.conflicts[source] = doc["revision"]
            elif decision == "withhold" or (
                self.trust and doc["revision"] < self.trust["publishers"][source]["minimum_revision"]
            ):
                below_checkpoint.add(source)
            else:
                incoming.setdefault(source, {}).setdefault(doc["revision"], []).append(doc)
        self.files = current
        for source, cutoff in self.excluded.items():
            if source in self.latest and self.latest[source]["revision"] <= cutoff:
                del self.latest[source]
            versions = incoming.get(source, {})
            retained = {revision: doc for revision, doc in versions.items() if revision > cutoff}
            if retained:
                incoming[source] = retained
            else:
                incoming.pop(source, None)
                warnings.append(f"Current encrypted snapshot is unavailable to this recipient · {source}")
        for source, revision in self.conflicts.items():
            incoming.pop(source, None)
            self.latest.pop(source, None)
            warnings.append(f"Snapshot differs from its stored checkpoint · {source} · revision {revision}")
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
                self.conflicts[source] = conflict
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
        for source in sorted(below_checkpoint - incoming.keys()):
            warnings.append(f"No snapshot reaches the trusted checkpoint · {source}")
        for source in self.latest.keys() - incoming.keys():
            warnings.append(f"Missing snapshot · {self.latest[source]['owner']} · showing previous report")
        self.warnings = warnings
