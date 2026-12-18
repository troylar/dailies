"""Receive a bounded stream of encrypted progress observations into a local vault."""

import json
import os
import re
import sqlite3
import stat
import sys
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import (
    policy,
    privacy,
    team,
    team_blocks,
    team_checkpoints,
    team_crypto,
    team_pipe,
    team_progress,
    vault,
)
from .storage import Store
from .tracker import Error, require

FORMAT = "dailies.team.progress.v1"
MAX_BATCH = 256 * 1024
MAX_PENDING = 64
MAX_BATCHES = 4096
MAX_SCAN_BYTES = 64 * 1024 * 1024


def positive(value):
    return type(value) is int and 0 < value < 2**53


def fingerprint(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def contract(grant):
    require(
        isinstance(grant, dict)
        and ("plan_issue" not in grant or team.label(grant["plan_issue"]))
        and grant.get("allow_pipe", True) is True
        and set(grant) - {"plan_issue", "allow_pipe"}
        == {
            "format",
            "exchange",
            "source",
            "stream",
            "project",
            "epoch",
            "recipient",
            "public_key",
            "expires",
            "enabled",
        }
        and grant["format"] == FORMAT
        and team.label(grant["exchange"])
        and team.EXCHANGE.fullmatch(grant["exchange"])
        and team.label(grant["source"])
        and team.SOURCE.fullmatch(grant["source"])
        and team.label(grant["stream"])
        and team.SOURCE.fullmatch(grant["stream"])
        and team.label(grant["project"])
        and positive(grant["epoch"])
        and fingerprint(grant["recipient"])
        and fingerprint(grant["public_key"])
        and positive(grant["expires"])
        and type(grant["enabled"]) is bool,
        "Invalid progress stream grant.",
    )
    return team.digest([grant["exchange"], grant["stream"]])


def validate(doc, grant):
    require(
        set(doc)
        == {"source", "revision", "grant", "previous", "events"}
        | ({"plan"} if "plan_issue" in grant else set())
        and doc["source"] == grant["source"]
        and doc["grant"] == team.digest(grant)
        and positive(doc["revision"])
        and doc["revision"] <= MAX_BATCHES
        and (doc["previous"] is None if doc["revision"] == 1 else fingerprint(doc["previous"]))
        and isinstance(doc["events"], list)
        and 0 < len(doc["events"]) <= 100,
        "Invalid batch sequence, grant or contents.",
    )
    for event in doc["events"]:
        require(
            isinstance(event, dict)
            and set(event) == {"seq", "project", "key", "done", "total", "at"}
            and positive(event["seq"])
            and event["project"] == grant["project"]
            and team.label(event["key"])
            and type(event["done"]) is int
            and type(event["total"]) is int
            and 0 <= event["done"] <= event["total"] < 2**53
            and team.valid_time(event["at"]),
            "Invalid progress observation.",
        )
    privacy.screen(doc["events"], "progress observations")
    if "plan_issue" in grant:
        from . import team_plans

        require(len(doc["events"]) == 1, "Select a single issue plan.")
        team_plans.validate(doc["plan"], doc["events"][0], grant)


def verified_envelope(raw, grant):
    require(len(raw) <= MAX_BATCH, "Progress batch exceeds 256 KiB.")
    try:
        envelope = json.loads(raw, object_pairs_hook=policy.unique_object)
    except (ValueError, RecursionError) as exc:
        raise Error("Unreadable progress batch.") from exc
    header = team_crypto.verify(
        envelope, grant["exchange"], {grant["source"]: bytes.fromhex(grant["public_key"])}
    )
    require(set(envelope["recipients"]) == {grant["recipient"]}, "Unexpected progress audience.")
    return envelope, header


def open_batch(raw, grant, recipient):
    envelope, header = verified_envelope(raw, grant)
    bundle = team_crypto.open_bundle(envelope, header, recipient, MAX_BATCH)
    require(
        set(bundle) == {"exchange", "format", "snapshot"} and bundle["format"] == FORMAT,
        "Unsupported progress batch.",
    )
    validate(bundle["snapshot"], grant)
    return bundle["snapshot"]


def tables(db):
    team_progress.tables(db)
    db.execute("""CREATE TABLE IF NOT EXISTS progress_streams(
        scope TEXT PRIMARY KEY, epoch INTEGER, grant_hash TEXT, cursor INTEGER, dispute INTEGER)""")
    db.execute("""CREATE TABLE IF NOT EXISTS progress_batches(
        scope TEXT, position INTEGER, digest TEXT, body TEXT, PRIMARY KEY(scope, position))""")
    db.execute("""CREATE TABLE IF NOT EXISTS progress_events(
        scope TEXT, seq INTEGER, position INTEGER, body TEXT, PRIMARY KEY(scope, seq))""")
    db.execute("CREATE INDEX IF NOT EXISTS progress_order ON progress_events(scope,position,seq)")
    # Compare the original records directly, even if a derived summary is stale.
    db.execute("""CREATE INDEX IF NOT EXISTS progress_by_issue
                  ON progress_events(scope,json_extract(body,'$.key'),seq)""")
    db.execute("""CREATE INDEX IF NOT EXISTS dependency_events
                  ON events(feature,seq) WHERE json_extract(event,'$.dependency')=1""")


def admit(db, scope, grant):
    state = db.execute(
        "SELECT epoch,grant_hash,cursor,dispute FROM progress_streams WHERE scope=?", (scope,)
    ).fetchone()
    epoch, identity = grant["epoch"], team.digest(grant)
    if state and state[0] >= epoch:
        require(state[:2] == (epoch, identity), "Stale or conflicting stream grant.")
        return state[2:]
    # Every membership change starts a fresh sequence and retires the old projection.
    from .team_matches import clear

    clear(db, scope)
    team_progress.clear(db, scope)
    db.execute("DELETE FROM progress_horizon WHERE scope=?", (scope,))
    db.execute("DELETE FROM progress_events WHERE scope=?", (scope,))
    db.execute("DELETE FROM progress_batches WHERE scope=?", (scope,))
    db.execute("INSERT OR REPLACE INTO progress_streams VALUES (?,?,?,0,NULL)", (scope, epoch, identity))
    return 0, None


def enqueue(db, scope, doc, cursor, dispute):
    position, digest = doc["revision"], team.digest(doc)
    row = db.execute(
        "SELECT digest FROM progress_batches WHERE scope=? AND position=?", (scope, position)
    ).fetchone()
    if row:
        if row[0] != digest:
            return min(dispute or position, position)
    else:
        require(
            position <= cursor + MAX_PENDING, "Batch outside receive window. Replay missing batches first."
        )
        db.execute(
            "INSERT INTO progress_batches VALUES (?,?,?,?)",
            (scope, position, digest, team.encoded(doc).decode()),
        )
    return dispute


def apply_batch(db, scope, position, doc):
    if position > 1:
        previous = db.execute(
            "SELECT digest FROM progress_batches WHERE scope=? AND position=?", (scope, position - 1)
        ).fetchone()
        if doc["previous"] != previous[0]:
            return False
    db.execute("SAVEPOINT batch_events")
    for event in doc["events"]:
        body = team.encoded(event).decode()
        row = db.execute(
            "SELECT body FROM progress_events WHERE scope=? AND seq=?", (scope, event["seq"])
        ).fetchone()
        if row and row[0] != body:
            db.execute("ROLLBACK TO batch_events")
            db.execute("RELEASE batch_events")
            return False
        db.execute(
            "INSERT OR IGNORE INTO progress_events VALUES (?,?,?,?)", (scope, event["seq"], position, body)
        )
    db.execute("RELEASE batch_events")
    # Retain only the current plan in addition to pending batches. Older
    # digests still reject forks. A disputed stream never displays a plan.
    discard = position - 1 if "plan" in doc else position
    db.execute("UPDATE progress_batches SET body=NULL WHERE scope=? AND position=?", (scope, discard))
    return True


def advance(db, scope, cursor, dispute):
    if dispute:
        cursor = min(cursor, dispute - 1)
    while dispute is None or cursor + 1 < dispute:
        row = db.execute(
            "SELECT body FROM progress_batches WHERE scope=? AND position=?", (scope, cursor + 1)
        ).fetchone()
        if row is None:
            break
        if not apply_batch(db, scope, cursor + 1, json.loads(row[0])):
            dispute = cursor + 1
            break
        cursor += 1
    return cursor, dispute


class FolderMissing(Error):
    """The selected directory became unavailable during enumeration."""


def selected_folders(folder: str | Path | list[str] | tuple[Path, ...]) -> tuple[Path, ...]:
    values = folder if isinstance(folder, (list, tuple)) else (folder,)
    require(1 <= len(values) <= 8, "Select one to eight exchange folders.")
    paths = tuple(Path(value).expanduser() for value in values)
    require(len({path.resolve() for path in paths}) == len(paths), "Select distinct exchange folders.")
    return paths


def _identity(directory: Path) -> tuple[int, int]:
    info = directory.lstat()
    require(stat.S_ISDIR(info.st_mode), "Select a local exchange directory.")
    return info.st_dev, info.st_ino


def candidates(folder):
    # Consumers read each file before resuming iteration. Check even the first
    # directory again after the final read, before returning a usable scan.
    directories = selected_folders(folder)
    try:
        original = tuple(map(_identity, directories))
        yield from _entries(directories)
        if original != tuple(map(_identity, directories)):
            raise FolderMissing("Exchange folder replaced. Retry the full scan.")
    except FileNotFoundError as exc:
        raise FolderMissing("Exchange folder unavailable.") from exc


def _entries(directories):
    count = 0
    for directory in directories:
        with os.scandir(directory) as entries:
            for entry in entries:
                count += 1
                require(
                    count <= 2 * MAX_BATCHES,
                    "Too many directory entries. Select a smaller exchange folder.",
                )
                if entry.name.startswith("progress-") and entry.name.endswith(".json"):
                    yield entry


def signature(folder):
    files = {}
    for entry in candidates(folder):
        try:
            info = entry.stat(follow_symlinks=False)
        except FileNotFoundError:
            continue
        files[entry.path] = (
            info.st_dev,
            info.st_ino,
            info.st_size,
            info.st_mode,
            info.st_mtime_ns,
            info.st_ctime_ns,
        )
    return files


def scan(folder, grant, recipient):
    """Read a bounded set before acquiring the workspace writer lock."""
    documents = []
    # Exact ciphertext only, bounded by MAX_SCAN_BYTES and scoped to this grant and scan.
    opened = {}
    skipped = 0
    remaining = MAX_SCAN_BYTES
    for entry in candidates(folder):
        path = Path(entry.path)
        try:
            raw = team.read_regular(path, MAX_BATCH)
        except (OSError, ValueError):
            remaining -= MAX_BATCH
            require(remaining >= 0, "Too many unreadable files in exchange folder.")
            skipped += 1
            continue
        remaining -= len(raw)
        require(remaining >= 0, "Folder exceeds 64 MiB. Select a smaller exchange folder.")
        if raw not in opened:
            try:
                opened[raw] = open_batch(raw, grant, recipient)
            except (ValueError, RecursionError):
                opened[raw] = None
        doc = opened[raw]
        if doc is None:
            skipped += 1
        else:
            documents.append(doc)
    documents.sort(key=lambda doc: doc["revision"])
    return documents, skipped


def _stream_stamp(db, scope):
    """Scheduling hint only. Look up one stream and at most MAX_PENDING future positions."""
    return db.execute(
        """SELECT s.epoch,s.grant_hash,s.cursor,s.dispute,h.position,b.digest,
                  (SELECT count(*) FROM progress_batches AS pending
                   WHERE pending.scope=s.scope AND pending.position>s.cursor
                   AND pending.position<=s.cursor+?)
           FROM progress_streams AS s
           LEFT JOIN progress_horizon AS h ON h.scope=s.scope
           LEFT JOIN progress_batches AS b ON b.scope=s.scope AND b.position=s.cursor
           WHERE s.scope=?""",
        (MAX_PENDING, scope),
    ).fetchone()


@dataclass
class _Watch:
    stamp: tuple | None = None


def receive(
    db, grant, recipient, raw=None, *, file=None, folder=None, authority=None, target=None, watch=None
):
    """Reconcile membership, then atomically apply authenticated observations."""

    def check_authority() -> None:
        # Both transactions can replace stored state, even when no file is delivered.
        if authority is not None:
            require(
                team.read_regular(authority[0], team.MAX_TRUST) == authority[1],
                "Receiver grant changed during delivery. Run again with the current grant.",
            )

    scope = contract(grant)
    require(recipient[2] == grant["recipient"], "Select the granted recipient key.")
    if file:
        # An unreadable input must not reconcile a higher grant epoch.
        if team_checkpoints.is_retired(db, grant["exchange"], grant["public_key"]):
            return {"status": "retired"}
        raw = team.read_regular(Path(file).expanduser(), MAX_BATCH)
    with db:
        db.execute("BEGIN IMMEDIATE")
        if team_checkpoints.is_retired(db, grant["exchange"], grant["public_key"]):
            return {"status": "retired"}
        tables(db)
        cursor, dispute = admit(db, scope, grant)
        check_authority()
        if not grant["enabled"] or grant["expires"] <= time.time():
            return {"status": "suspended", "cursor": cursor}

    if folder is not None:
        documents, skipped = scan(folder, grant, recipient)
    else:
        documents = [] if raw is None else [open_batch(raw, grant, recipient)]
    with db:
        db.execute("BEGIN IMMEDIATE")
        # The scan runs outside the write transaction. Recheck before admitting
        # an epoch or touching the projection, including on a status-only read.
        if team_checkpoints.is_retired(db, grant["exchange"], grant["public_key"]):
            return {"status": "retired"}
        cursor, dispute = admit(db, scope, grant)
        require(grant["expires"] > time.time(), "Expired progress grant.")
        deferred = 0
        before = cursor
        for doc in documents:
            if folder is not None and doc["revision"] > cursor + MAX_PENDING:
                deferred += 1
                continue
            dispute = enqueue(db, scope, doc, cursor, dispute)
            cursor, dispute = advance(db, scope, cursor, dispute)
        if deferred:
            # Sorted scan. Remember only the furthest authenticated position, never the deferred payload.
            db.execute(
                """INSERT INTO progress_horizon VALUES(?,?) ON CONFLICT(scope)
                        DO UPDATE SET position=max(position,excluded.position)""",
                (scope, documents[-1]["revision"]),
            )
        ahead = team_progress.horizon(db, scope)
        team_progress.refresh(db, scope, grant, cursor)
        db.execute("UPDATE progress_streams SET cursor=?,dispute=? WHERE scope=?", (cursor, dispute, scope))
        pending = db.execute(
            "SELECT count(*) FROM progress_batches WHERE scope=? AND position>?", (scope, cursor)
        ).fetchone()[0]
        count = db.execute(
            "SELECT count(*) FROM progress_events WHERE scope=? AND position<=?", (scope, cursor)
        ).fetchone()[0]
        recent = db.execute(
            "SELECT body FROM progress_events WHERE scope=? AND position<=? ORDER BY position DESC,seq DESC LIMIT 10",
            (scope, cursor),
        )
        result = dict(
            status="conflict" if dispute else "gap" if pending or ahead > cursor else "current",
            cursor=cursor,
            withheld=pending,
            dispute=dispute,
            observations=count,
            recent=[json.loads(body) for (body,) in recent],
        )
        if folder is not None:
            if skipped and result["status"] == "current":
                result["status"] = "review"
            result.update(
                verified=len(documents),
                skipped=skipped,
                deferred=deferred,
                advanced=max(0, cursor - before),
                missing=cursor + 1 if result["status"] == "gap" else None,
            )
            if result["status"] == "gap":
                result.update(team_progress.gap_details(db, scope, cursor, ahead, skipped))
        if target is not None and result["status"] == "current":
            from . import team_compare

            result["status"] = team_compare.receiver_status(db, grant, scope, cursor, target)
        if watch is not None:
            # Capture the same transaction as the receipt. Sampling after commit
            # could hide an intervening writer until the periodic rescan.
            watch.stamp = _stream_stamp(db, scope)
        check_authority()
        require(grant["expires"] > time.time(), "Expired progress grant.")
        return result


def command(
    path,
    grant,
    recipient_key,
    file=None,
    folder=None,
    *,
    expected=None,
    pipe=False,
    target=None,
    watch=None,
):
    require(vault.selected(path), "Select an existing protected receiving workspace.")
    workspace, authority, key = (Path(value).expanduser() for value in (path, grant, recipient_key))
    directory = selected_folders(folder) if folder is not None else None
    for shared in (Path(file).expanduser().parent,) if file else directory or ():
        for private in (workspace, authority, key):
            team.outside_shared(private, shared, "Keep receiver state outside the batch folder.")
    trusted = team.read_regular(authority, team.MAX_TRUST)
    require(expected is None or trusted == expected, "Grant changed. Review and restart the receiver.")
    local = policy.load_yaml(trusted.decode())
    recipient = team_crypto.recipient_key(key)
    data = None
    if pipe:
        require(file is None and folder is None, "Choose a single receive route.")
        contract(local)
        fd = team_pipe.endpoint(sys.stdin, local)
        require(local["enabled"] and local["expires"] > time.time(), "Pipe grant suspended or expired.")
        data = team_pipe.read(fd, MAX_BATCH)
        # Validate before a new grant epoch can replace received state.
        open_batch(data, local, recipient)
    with closing(Store(workspace, existing=True).db) as db:
        return receive(
            db,
            local,
            recipient,
            data,
            file=file,
            folder=directory,
            authority=(authority, trusted),
            target=target,
            watch=watch,
        )


def _poll_receiver(path, grant, scope, watch):
    with closing(Store(path, read_only=True).db) as db:
        retired = team_checkpoints.is_retired(db, grant["exchange"], grant["public_key"])
        changed = watch.stamp is not None and _stream_stamp(db, scope) != watch.stamp
        return retired, changed


def follow(path, grant, recipient_key, folder, interval, *, target=None, deadline=None):
    """Use metadata for scheduling only. Every delivery goes through command()."""
    require(folder, "--follow requires --folder.")
    require(1 <= interval <= 3600, "Use an interval of 1 to 3600 seconds.")
    directory = selected_folders(folder)
    authority = Path(grant).expanduser()
    key = Path(recipient_key).expanduser()
    require(vault.selected(path), "Select an existing protected receiving workspace.")
    for shared in directory:
        for private in (Path(path).expanduser(), authority, key):
            team.outside_shared(private, shared, "Keep receiver state outside the batch folder.")
    trusted = team.read_regular(authority, team.MAX_TRUST)
    local = policy.load_yaml(trusted.decode())
    scope = contract(local)
    watch = _Watch()
    if target is not None:
        from . import team_compare

        require(
            team_compare.same_grant(local, target),
            "Check the publisher code, grant and epoch before receiving.",
        )
    previous = last = None
    refresh = 0
    while deadline is None or time.monotonic() < deadline:
        require(
            team.read_regular(authority, team.MAX_TRUST) == trusted,
            "Grant changed. Review and restart the receiver.",
        )
        require(
            team_crypto.recipient_key(key)[2] == local["recipient"], "Select the granted recipient key."
        )
        # A local retirement changes neither the grant nor the sync directory.
        # Check on every poll, even when the directory is offline.
        retired, changed = _poll_receiver(path, local, scope, watch)
        if retired:
            yield {"status": "retired"}
            return
        suspended = not local["enabled"] or local["expires"] <= time.time()
        try:
            current = None if suspended else signature(directory)
            if suspended or changed or current != previous or time.monotonic() >= refresh:
                result = command(
                    path, grant, recipient_key, folder=folder, expected=trusted, target=target, watch=watch
                )
                previous = current
                refresh = time.monotonic() + 300
            else:
                result = None
        except FolderMissing:
            previous = None
            result = {"status": "offline"}
        if result is not None:
            snapshot = {k: v for k, v in result.items() if k != "advanced"}
            if snapshot != last:
                last = snapshot
                yield result
            if result["status"] in ("suspended", "conflict", "retired"):
                return
        delay = min(interval, max(0, local["expires"] - time.time()))
        if deadline is not None:
            delay = min(delay, max(0, deadline - time.monotonic()))
        time.sleep(delay)


def observations(db, project, issues):
    require(0 < len(issues) <= 100 and len(set(issues)) == len(issues), "Select 1–100 distinct issues.")
    rows = []
    for issue in issues:
        row = db.execute(
            "SELECT revision,body FROM summaries WHERE feature=? AND project=?", (issue, project)
        ).fetchone()
        require(row, "Select an existing issue in the granted project.")
        summary = json.loads(row[1])
        rows.append(
            dict(
                seq=row[0],
                project=project,
                key=issue,
                done=summary["done"],
                total=summary["total"],
                at=summary["updated"],
            )
        )
    return rows


def queue(db, scope, grant, signer, recipients, issues, replay, reviewed=None):
    from . import rollouts

    if replay is not None:
        require(positive(replay), "Choose a positive replay position.")
        row = db.execute(
            "SELECT payload FROM progress_outbox WHERE scope=? AND position=?", (scope, replay)
        ).fetchone()
        require(row, "No queued batch at that position.")
        return replay, row[0]
    last = db.execute(
        "SELECT position,digest FROM progress_outbox WHERE scope=? ORDER BY position DESC LIMIT 1", (scope,)
    ).fetchone()
    position = last[0] + 1 if last else 1
    doc = dict(
        source=grant["source"],
        revision=position,
        grant=team.digest(grant),
        previous=last[1] if last else None,
        events=[reviewed["event"]] if reviewed else observations(db, grant["project"], issues),
        **({"plan": reviewed["plan"]} if reviewed else {}),
    )
    validate(doc, grant)
    bundle = dict(format=FORMAT, exchange=grant["exchange"], snapshot=doc)
    payload = rollouts.encoded(team_crypto.seal(bundle, signer, recipients))
    require(len(payload) <= MAX_BATCH, "Progress batch exceeds 256 KiB. Select fewer issues.")
    db.execute("INSERT INTO progress_outbox VALUES (?,?,?,?)", (scope, position, team.digest(doc), payload))
    return position, payload


def publisher_tables(db):
    """Use the same publisher layout for new sends and offline conversion."""
    db.execute("""CREATE TABLE IF NOT EXISTS progress_grants(
             scope TEXT PRIMARY KEY, epoch INTEGER, digest TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS progress_outbox(
            scope TEXT, position INTEGER, digest TEXT, payload BLOB, PRIMARY KEY(scope,position))""")


def send(path, grant, signing_key, recipients, folder, issue, replay, *, plan=None, pipe=False):
    from . import kits, rollouts, sharing

    require(not pipe or folder is None, "Choose a single send route.")
    targets = () if pipe else selected_folders(folder)
    workspace, authority, key, keys = (
        Path(value).expanduser() for value in (path, grant, signing_key, recipients)
    )
    for target in targets:
        require(target.is_dir(), "Select an existing batch folder.")
        for private in (workspace, authority, key, keys):
            team.outside_shared(private, target, "Keep publisher state outside the batch folder.")
    directories = tuple(map(_identity, targets))
    raw = team.read_regular(authority, team.MAX_TRUST)
    local = policy.load_yaml(raw.decode())
    scope = contract(local)
    if pipe:
        fd = team_pipe.endpoint(sys.stdout, local)
        require(local["enabled"] and local["expires"] > time.time(), "Pipe grant suspended or expired.")
    require(
        replay is not None or ("plan_issue" in local) == (plan is not None),
        "Use --plan only with a dedicated plan grant and --issue only with a counts grant.",
    )
    signer = kits.sealing_key(key)
    audience = team_crypto.recipient_list(keys)
    require(
        signer.public_key().public_bytes_raw().hex() == local["public_key"]
        and set(audience[1]) == {local["recipient"]},
        "Check the granted publisher and recipient keys.",
    )
    store = Store(workspace, existing=True)
    with closing(store.db) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            generation = sharing.permit(store)
            team_blocks.permit(db, local["recipient"])
            require(
                db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
                == local["source"],
                "Grant belongs to a different publisher.",
            )
            if plan is not None:
                from . import team_plans

                require(
                    local["enabled"]
                    and local["expires"] > time.time()
                    and team.read_regular(authority, team.MAX_TRUST) == raw
                    and plan == team_plans.review(store, local)["confirm"],
                    "Plan or grant changed. Review team-plan preview again.",
                )
            publisher_tables(db)
            old = db.execute("SELECT epoch,digest FROM progress_grants WHERE scope=?", (scope,)).fetchone()
            identity = team.digest(local)
            require(
                not old or old[0] < local["epoch"] or old == (local["epoch"], identity),
                "Stale or conflicting publisher grant.",
            )
            db.execute(
                "INSERT OR REPLACE INTO progress_grants VALUES (?,?,?)", (scope, local["epoch"], identity)
            )
            if old and old[0] != local["epoch"]:
                db.execute("DELETE FROM progress_outbox WHERE scope=?", (scope,))
            if not local["enabled"] or local["expires"] <= time.time():
                require(not pipe, "Pipe grant suspended or expired.")
                return {"status": "suspended"}
        with db:
            db.execute("BEGIN IMMEDIATE")
            sharing.permit(store, generation)
            team_blocks.permit(db, local["recipient"])
            require(
                db.execute("SELECT digest FROM progress_grants WHERE scope=?", (scope,)).fetchone()[0]
                == identity,
                "Publication grant changed. Recheck membership.",
            )
            reviewed = None
            if plan is not None:
                from . import team_plans

                reviewed = team_plans.review(store, local)
                require(
                    plan == reviewed["confirm"], "Plan or grant changed. Review team-plan preview again."
                )
            position, payload = queue(db, scope, local, signer, audience, issue, replay, reviewed)

        @contextmanager
        def authorized():
            with db:
                db.execute("BEGIN IMMEDIATE")
                sharing.permit(store, generation)
                team_blocks.permit(db, local["recipient"])
                require(
                    team.read_regular(authority, team.MAX_TRUST) == raw
                    and local["expires"] > time.time()
                    and db.execute("SELECT digest FROM progress_grants WHERE scope=?", (scope,)).fetchone()
                    == (identity,),
                    "Publication grant changed. Recheck membership.",
                )
                yield

        if pipe:
            try:
                envelope, header = verified_envelope(payload, local)
                require(
                    header.revision == position and rollouts.encoded(envelope) == payload,
                    "Invalid queued batch.",
                )
                team_pipe.write(fd, payload, authorized)
            except (OSError, ValueError, sqlite3.Error) as exc:
                raise Error(
                    f"Pipe transfer incomplete. Review membership and receipt before retrying with --replay {position}."
                ) from exc
            return dict(status="pipe written", position=position, delivery="unknown")

        # One durable position, separate writes. Recheck permission after each
        # slow folder without holding the writer lock across destinations.
        filename = f"progress-{team_crypto.fingerprint(payload)}.json"
        for number, target in enumerate(targets, 1):
            output = target / filename
            try:
                with authorized():
                    require(_identity(target) == directories[number - 1], "Batch folder replaced.")
                    try:
                        rollouts.private_file(output, lambda tmp: tmp.write_bytes(payload))
                    except FileExistsError:
                        require(
                            team.read_regular(output, MAX_BATCH) == payload,
                            "Existing batch differs. Review the folder.",
                        )
                    require(_identity(target) == directories[number - 1], "Batch folder replaced.")
            except (OSError, ValueError, sqlite3.Error) as exc:
                if len(targets) == 1 and isinstance(exc, Error):
                    raise
                raise Error(
                    f"Batch queued. Stopped at folder {number} of {len(targets)}. Check membership and team-outbox before retrying with --replay {position}."
                ) from exc
        if len(targets) == 1:
            return dict(status="written locally", position=position, file=str(output))
        return dict(status="written locally", position=position, copies=len(targets), delivery="unknown")
