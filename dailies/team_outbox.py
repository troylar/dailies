"""Read-only, bounded comparison of queued ciphertext with local folder copies."""

import json
import os
import stat
import time
from contextlib import closing
from pathlib import Path

from . import policy, sharing, team, team_batches, team_blocks, team_crypto
from .storage import Store
from .tracker import Error, require

SCHEMA = "dailies.team-outbox.v1"
PAGE = 50
CHANGED = "Publisher or grant changed. Check membership and inspect the outbox again."
OFFLINE = "Batch folder unavailable or replaced. Check local sync and try again."


def _grant(path: Path) -> bytes:
    try:
        return team.read_regular(path, team.MAX_TRUST)
    except (OSError, ValueError):
        raise Error("Cannot read the progress grant. Check the selected regular file.") from None


def _folder(path: Path) -> os.stat_result:
    try:
        info = path.lstat()
    except OSError as exc:
        raise Error(OFFLINE) from exc
    require(stat.S_ISDIR(info.st_mode), OFFLINE)
    return info


def _compare(folder: Path, payload: bytes) -> str:
    expected = folder / f"progress-{team_crypto.fingerprint(payload)}.json"
    try:
        raw = team.read_regular(expected, team_batches.MAX_BATCH)
    except FileNotFoundError:
        return "missing"
    except (OSError, ValueError):
        return "review"
    return "present" if raw == payload else "review"


def _state(store: Store, grant: dict, scope: str, generation: int | None) -> tuple[int, int]:
    """Check the publisher and count queued positions in one short read transaction."""
    db = store.db
    with db:
        db.execute("BEGIN")
        return queue_state(store, grant, scope, generation)


def queue_state(store: Store, grant: dict, scope: str, generation: int | None) -> tuple[int, int]:
    """Check publisher and grant in the caller's open read transaction."""
    db = store.db
    version = sharing.permit(store, generation)
    team_blocks.permit(db, grant["recipient"])
    source = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()
    require(source == (grant["source"],), "Grant belongs to a different publisher.")
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='progress_grants'"
    ).fetchone():
        return version, 0
    row = db.execute("SELECT epoch,digest FROM progress_grants WHERE scope=?", (scope,)).fetchone()
    if row is None:
        return version, 0
    require(row == (grant["epoch"], team.digest(grant)), CHANGED)
    count, first, last = db.execute(
        "SELECT count(*),min(position),max(position) FROM progress_outbox WHERE scope=?", (scope,)
    ).fetchone()
    require(
        not count or (first == 1 and last == count <= team_batches.MAX_BATCHES),
        "Incomplete local queue. Review the publisher backup.",
    )
    return version, count


def command(path: str, grant: str, folder: str | list[str], start: int) -> dict:
    """Observe one page. No signing key, folder enumeration or publication is needed."""
    require(1 <= start <= team_batches.MAX_BATCHES, "Choose a batch position from 1 to 4096.")
    workspace, authority = (Path(value).expanduser() for value in (path, grant))
    targets = team_batches.selected_folders(folder)
    for target in targets:
        for private in (workspace, authority):
            team.outside_shared(private, target, "Keep publisher state outside the batch folder.")
    raw = _grant(authority)
    try:
        local = policy.load_yaml(raw.decode())
    except (ValueError, OverflowError):
        raise Error("Check the progress grant. Use valid UTF-8 YAML.") from None
    scope = team_batches.contract(local)
    if not local["enabled"] or local["expires"] <= time.time():
        return dict(schema=SCHEMA, status="suspended")
    directories = tuple(map(_folder, targets))
    store = Store(workspace, read_only=True)
    with closing(store.db) as db:
        generation, count = _state(store, local, scope, None)
        require(start <= max(1, count), "No queued batch at that position.")
        end = min(count, start + PAGE // len(targets) - 1)
        items = []
        if count:
            # Release the read transaction before accessing potentially slow synced files.
            rows = db.execute(
                """SELECT position,substr(payload,1,?) FROM progress_outbox
                WHERE scope=? AND position BETWEEN ? AND ? ORDER BY position""",
                (team_batches.MAX_BATCH + 1, scope, start, end),
            ).fetchall()
            require(len(rows) == end - start + 1, CHANGED)
            for position, payload in rows:
                require(
                    isinstance(payload, bytes) and 0 < len(payload) <= team_batches.MAX_BATCH,
                    "Invalid queued batch. Review the publisher backup.",
                )
                copies = [_compare(target, payload) for target in targets]
                status = max(copies, key=("present", "missing", "review").index)
                item = dict(position=position, status=status)
                if len(targets) > 1:
                    item["copies"] = copies
                items.append(item)
        for target, directory in zip(targets, directories, strict=True):
            require(os.path.samestat(directory, _folder(target)), OFFLINE)
        # New positions may have arrived. Never mix two queue revisions on a page.
        require(_state(store, local, scope, generation) == (generation, count), CHANGED)
        require(_grant(authority) == raw and local["expires"] > time.time(), CHANGED)
    return dict(
        schema=SCHEMA,
        status="checked",
        epoch=local["epoch"],
        queued=count,
        items=items,
        next_start=end + 1 if end < count else None,
        delivery="unknown",
    )


def display(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result))
        return
    if result["status"] == "suspended":
        print("Suspended · Outbox withheld")
        return
    print(f"Epoch {result['epoch']} · {result['queued']} queued · Delivery unknown")
    for item in result["items"]:
        position = item["position"]
        label = {
            "present": "Present locally",
            "review": "Review file before replay",
            "missing": f"Missing locally · Check sync before --replay {position}",
        }[item["status"]]
        print(f"  Batch {position} · {label}")
        for number, status in enumerate(item.get("copies", ()), 1):
            print(f"    Folder {number} · {status.capitalize()}")
    if result["next_start"]:
        print("Continue with --start", result["next_start"])
