"""Inspect selected grant files against one local publisher snapshot."""

import json
import os
import shutil
import sqlite3
import stat
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path

from . import team, team_batches, team_blocks, team_grants, vault
from .storage import Store
from .tracker import Error, require

MAX_FILES = 1024
SCHEMA = "dailies.team-grant-inventory.v1"
UNREADABLE = "Publisher workspace could not be read. Check its permissions and try again."
ACTIVE = "Publisher workspace has an active write. Try again after it finishes."
OUTSIDE = "The temporary folder is inside the publisher workspace folder. Choose a temporary folder outside it and try again."


def _candidate(name, index):
    try:
        _, grant = team_grants.load_grant(Path(name).expanduser())
        scope = team_batches.contract(grant)
        return scope, team.digest(grant), grant
    except (ValueError, RuntimeError):
        raise Error(f"Check grant file {index}. Select a readable local grant YAML file.") from None


def _temp_candidates(windows=os.name == "nt"):
    """List temporary folders in the order `tempfile` tries them, without probing any by writing."""
    if tempfile.tempdir is not None:
        return [tempfile.tempdir]
    names = [os.environ.get(key) for key in ("TMPDIR", "TEMP", "TMP")]
    if windows:
        names += [
            os.path.expanduser(r"~\AppData\Local\Temp"),
            os.path.expandvars(r"%SYSTEMROOT%\Temp"),
            "C:\\TEMP",
            "C:\\TMP",
            "\\TEMP",
            "\\TMP",
        ]
    else:
        names += ["/tmp", "/var/tmp", "/usr/tmp"]
    try:
        names.append(os.getcwd())
    except OSError:
        pass
    return [os.path.abspath(name) for name in names if name]


def _scratch_folder(folder):
    """Create a private scratch folder in the first temporary folder that works.

    Candidates are inspected before anything is written to them, because `tempfile.gettempdir()`
    probes a candidate by creating a file there. A candidate that is the publisher folder or inside
    it is refused. Comparing device and inode covers symlinks, `..` and case-insensitive file systems.
    A checked candidate that cannot allocate a folder, such as a full volume, falls through to the next.
    """
    target = os.stat(folder)
    for name in _temp_candidates():
        if not os.path.isdir(name) or not os.access(name, os.W_OK | os.X_OK):
            continue
        resolved = Path(name).resolve()
        for ancestor in (resolved, *resolved.parents):
            require(not os.path.samestat(os.stat(ancestor), target), OUTSIDE)
        try:
            return tempfile.TemporaryDirectory(prefix="dailies-inventory-", dir=name)
        except OSError:
            continue
    raise Error(UNREADABLE)


def _stat_store(names):
    """Validate the publisher file and its sidecars without writing; return their identity tuples."""
    before = []
    for original in names:
        try:
            info = original.lstat()
        except FileNotFoundError:
            before.append(None)
            continue
        require(stat.S_ISREG(info.st_mode), "Select a regular publisher workspace file.")
        before.append((info.st_size, info.st_mtime_ns, info.st_ino))
    require(before[0], "Select an existing publishing workspace.")
    require(before[2] is None, ACTIVE)
    return before


@contextmanager
def _snapshot(path):
    """Yield a private copy of a plain publisher store so inspection never writes beside the live one."""
    try:
        source = Path(path).expanduser()
    except RuntimeError:
        raise Error("Select a local publishing workspace file.") from None
    require(source.name not in ("", ".", ".."), "Select a local publishing workspace file.")
    # A rollback journal means a writer may have spilled uncommitted pages into the main file.
    names = [source, *(source.with_name(source.name + suffix) for suffix in ("-wal", "-journal"))]
    try:
        _stat_store(names)
        scratch = _scratch_folder(source.parent)
    except OSError:
        raise Error(UNREADABLE) from None
    with scratch as private:
        copy = Path(private) / "snapshot.db"
        try:
            for _ in range(3):
                before = _stat_store(names)
                vanished = False
                for original, target, seen in zip(
                    names[:2], (copy, Path(str(copy) + "-wal")), before[:2], strict=True
                ):
                    target.unlink(missing_ok=True)
                    if seen is None:
                        continue
                    try:
                        shutil.copyfile(original, target)
                    except FileNotFoundError:
                        vanished = True
                        break
                    os.chmod(target, 0o600)
                if vanished:
                    continue
                after = [
                    (info.st_size, info.st_mtime_ns, info.st_ino) if (info := _lstat(original)) else None
                    for original in names
                ]
                if before == after:
                    break
            else:
                raise Error("Publisher workspace changed during inspection. Try again.")
            with copy.open("rb") as stream:
                require(stream.read(16) == b"SQLite format 3\x00", "Select a local publishing workspace.")
        except OSError:
            raise Error(UNREADABLE) from None
        yield copy


def _lstat(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def inventory(path, recipient_id, grant):
    """Count every recorded stream. Only exact current matches disclose selected metadata."""
    try:
        return _inventory(path, recipient_id, grant)
    except Error:
        raise
    except (OSError, ValueError, sqlite3.Error):
        # Boundary: system exceptions carry local paths, so none may reach the operator.
        raise Error(UNREADABLE) from None


def _inventory(path, recipient_id, grant):
    require(not vault.selected(path), "Select a local publishing workspace.")
    require(team_batches.fingerprint(recipient_id), "Use the full lowercase recipient fingerprint.")
    require(0 < len(grant) <= MAX_FILES, f"Select 1 to {MAX_FILES} local grant files.")
    # Complete file I/O before taking a snapshot so slow files never hold a read transaction.
    candidates = [_candidate(name, i) for i, name in enumerate(grant, 1)]
    matched = set()
    unrelated = 0
    unmatched = []
    items = []
    with (
        _snapshot(path) as copy,
        closing(Store(copy, read_only=True, existing=True).db) as db,
        db,
    ):
        db.execute("BEGIN")
        denied = team_blocks.blocked(db, recipient_id)
        source = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()
        tables = db.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN ('progress_grants','progress_outbox')"
        ).fetchone()[0]
        require(tables != 1, "Incomplete publisher storage. Check this workspace before continuing.")
        total = db.execute("SELECT count(*) FROM progress_grants").fetchone()[0] if tables else 0
        now = time.time()
        for index, (scope, digest, candidate) in enumerate(candidates, 1):
            if (
                not total
                or source != (candidate["source"],)
                or not db.execute(
                    "SELECT 1 FROM progress_grants WHERE scope=? AND epoch=? AND digest=?",
                    (scope, candidate["epoch"], digest),
                ).fetchone()
            ):
                unmatched.append(index)
                continue
            if scope in matched:
                continue
            matched.add(scope)
            if candidate["recipient"] != recipient_id:
                unrelated += 1
                continue
            state = "enabled" if candidate["expires"] > now else "expired"
            items.append(
                dict(
                    file=index,
                    project=candidate["project"],
                    exchange=candidate["exchange"],
                    stream=candidate["stream"],
                    epoch=candidate["epoch"],
                    kind="plan" if "plan_issue" in candidate else "counts",
                    state=state if candidate["enabled"] else "suspended",
                )
            )
    unknown = total - len(matched)
    return dict(
        schema=SCHEMA,
        status="review" if unknown or unmatched else "accounted",
        recipient_blocked=denied,
        recorded=total,
        unaccounted=unknown,
        other_streams=unrelated,
        unmatched_files=unmatched,
        items=items,
    )


def display(result, as_json):
    if as_json:
        print(json.dumps(result))
        return
    print(
        f"{len(result['items'])} matching streams · {result['other_streams']} for other recipients · {result['unaccounted']} unaccounted for · {result['recorded']} recorded here"
    )
    for item in result["items"]:
        print(
            f"File {item['file']} · {item['state']} · {item['project']} · {item['kind']} · {item['exchange']} / {item['stream']} · epoch {item['epoch']}"
        )
    if result["unmatched_files"]:
        print("Check stale or unknown files ·", ", ".join(map(str, result["unmatched_files"])))
    if result["unaccounted"]:
        print("Obtain the remaining current grants before ruling out other affected streams.")
    if result["recipient_blocked"]:
        print("Recipient key blocked here. The listed grants retain their original states.")
    else:
        print("Local publisher only · No grants changed. Review enabled matches before suspension.")
