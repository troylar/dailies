"""Latest observed task counts for one contiguous stream in a receiving vault."""

import json
import time
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

from . import team, team_checkpoints, team_crypto, vault
from .storage import Store
from .tracker import Error, require

SCHEMA = "dailies.team-progress.v1"
DEPENDENCY = "dailies.team-dependency.v1"
PAGE = 50
RECONCILE = "Run team-receive with the current grant before inspecting progress."
STALE = "Progress changed. Start again without --after."


def tables(db) -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS progress_horizon(
        scope TEXT PRIMARY KEY, position INTEGER)""")
    db.execute("""CREATE TABLE IF NOT EXISTS progress_heads(
        scope TEXT, issue TEXT, seq INTEGER, PRIMARY KEY(scope,issue), UNIQUE(scope,seq))""")
    db.execute("""CREATE TABLE IF NOT EXISTS progress_counts(
        scope TEXT PRIMARY KEY, grant_hash TEXT, cursor INTEGER, totals TEXT)""")


def clear(db, scope: str) -> None:
    db.execute("DELETE FROM progress_heads WHERE scope=?", (scope,))
    db.execute("DELETE FROM progress_counts WHERE scope=?", (scope,))


def head_count(db, scope):
    return db.execute("SELECT count(*) FROM progress_heads WHERE scope=?", (scope,)).fetchone()[0]


def horizon(db, scope):
    return db.execute(
        "SELECT coalesce(max(position),0) FROM progress_horizon WHERE scope=?", (scope,)
    ).fetchone()[0]


def refresh(db, scope: str, grant: dict, cursor: int) -> None:
    """Project only newly accepted positions. A dispute can move the prefix backward."""
    record = db.execute(
        "SELECT grant_hash,cursor,totals FROM progress_counts WHERE scope=?", (scope,)
    ).fetchone()
    identity = team.digest(grant)
    if (
        record
        and record[0] == identity
        and record[1] <= cursor
        and head_count(db, scope) == json.loads(record[2])["issues"]
    ):
        start = record[1]
        totals = json.loads(record[2])
    else:
        clear(db, scope)
        start = 0
        totals = dict(issues=0, unplanned=0, done=0, total=0)

    # Arithmetic stays in Python because a grant can contain more than 2**63 tasks in total.
    for seq, raw in db.execute(
        "SELECT seq,body FROM progress_events WHERE scope=? AND position>? AND position<=? ORDER BY position,seq",
        (scope, start, cursor),
    ):
        row = json.loads(raw)
        issue = team.digest(row["key"])
        old = db.execute(
            """SELECT h.seq,e.body FROM progress_heads h CROSS JOIN progress_events e
              ON h.scope=e.scope AND h.seq=e.seq WHERE h.scope=? AND h.issue=?""",
            (scope, issue),
        ).fetchone()
        if old:
            if old[0] >= seq:
                continue
            previous = json.loads(old[1])
            totals["unplanned"] -= int(previous["total"] == 0)
            for key in ("done", "total"):
                totals[key] -= previous[key]
        else:
            totals["issues"] += 1
        totals["unplanned"] += int(row["total"] == 0)
        for key in ("done", "total"):
            totals[key] += row[key]
        db.execute("INSERT OR REPLACE INTO progress_heads VALUES(?,?,?)", (scope, issue, seq))
    db.execute(
        "INSERT OR REPLACE INTO progress_counts VALUES(?,?,?,?)",
        (scope, identity, cursor, json.dumps(totals)),
    )


class MissingRequirement(Error):
    """The local dependency is absent from the latest plan."""


def requirement(db, local: str, target: str | None) -> tuple[str, str]:
    """Pin the whole dependency revision, including removal and later recreation."""
    row = db.execute(
        """SELECT seq,event FROM events INDEXED BY dependency_events WHERE feature=? AND json_extract(event,'$.dependency')=1
           ORDER BY seq DESC LIMIT 1""",
        (local,),
    ).fetchone()
    conditions = json.loads(row[1])["payload"] if row else {}
    if target not in conditions:
        raise MissingRequirement("Select an existing qualified dependency from depends.")
    return conditions[target], team.digest(row)


def require_dependency_indexes(db) -> None:
    require(
        db.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='index' AND name IN ('dependency_events','progress_by_issue')"
        ).fetchone()[0]
        == 2,
        RECONCILE,
    )


def compare(db, scope: str, grant: dict, cursor: int, dependency: list[str]) -> dict:
    """Compare only an explicit pair. The publisher never asserts the association."""
    local, reference, _, key = dependency
    require(team.label(key), "Specify a publisher issue key of at most 1024 characters.")
    target = team.reference(reference)
    require_dependency_indexes(db)
    condition, _ = requirement(db, local, target)
    result = dict(
        schema=DEPENDENCY,
        local=local,
        target=target,
        condition=condition,
        project=grant["project"],
        stream=grant["stream"],
        epoch=grant["epoch"],
        cursor=cursor,
        key=key,
        association="operator",
        source=grant["source"],
        grant=team.digest(grant),
        status="missing",
    )
    row = db.execute(
        """SELECT seq,body FROM progress_events INDEXED BY progress_by_issue
           WHERE scope=? AND json_extract(body,'$.key')=? AND position<=?
           ORDER BY seq DESC LIMIT 1""",
        (scope, key, cursor),
    ).fetchone()
    if not row:
        return result
    return dict(result, **observation(grant, key, *row, time.time()))


def observation(grant: dict, key: str, seq: int, raw: str, now: float) -> dict:
    """Classify a received report at a single time shared by the entire read."""
    item = json.loads(raw)
    require((item["key"], item["project"], item["seq"]) == (key, grant["project"], seq), RECONCILE)
    age = now - item["at"]
    status = "reported" if item["total"] else "unplanned"
    if age < 0:
        status = "future"
    elif age > team.STALE:
        status = "stale"
    return dict(status=status, observation={k: item[k] for k in ("seq", "at", "done", "total")})


class Stream(NamedTuple):
    scope: str
    cursor: int
    dispute: int | None
    body: str
    pending: int
    ahead: int
    status: str


def read_stream(db, grant: dict, recipient: str, schema: str, stream: str | None = None) -> Stream | dict:
    """Return a reconciled cursor or a public refusal with no progress details."""
    from .team_batches import contract

    scope = contract(grant)
    require(recipient == grant["recipient"], "Select the granted recipient key.")
    if stream is not None:
        require(stream == grant["stream"], "Select the expected publisher stream.")
    if team_checkpoints.is_retired(db, grant["exchange"], grant["public_key"]):
        return dict(schema=schema, status="retired")
    if not grant["enabled"] or grant["expires"] <= time.time():
        return dict(schema=schema, status="suspended")
    require(
        db.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN ('progress_counts','progress_heads','progress_horizon')"
        ).fetchone()[0]
        == 3,
        RECONCILE,
    )
    row = db.execute(
        """SELECT s.cursor,s.dispute,c.totals FROM progress_streams s JOIN progress_counts c
        ON c.scope=s.scope AND c.cursor=s.cursor AND c.grant_hash=s.grant_hash
        WHERE s.scope=? AND s.grant_hash=? AND s.epoch=?""",
        (scope, team.digest(grant), grant["epoch"]),
    ).fetchone()
    require(row, RECONCILE)
    cursor, dispute, body = row
    pending = db.execute(
        "SELECT count(*) FROM progress_batches WHERE scope=? AND position>?", (scope, cursor)
    ).fetchone()[0]
    ahead = horizon(db, scope)
    status = "conflict" if dispute else "gap" if pending or ahead > cursor else "current"
    return Stream(scope, cursor, dispute, body, pending, ahead, status)


def gap_details(db, scope, cursor, ahead, skipped=0):
    """Describe holes only between the accepted prefix and stored, verified batches."""
    from .team_batches import MAX_PENDING

    ranges = []
    previous = cursor
    held = set()
    for (position,) in db.execute(
        """SELECT position FROM progress_batches WHERE scope=? AND position>? AND position<=?
           ORDER BY position""",
        (scope, cursor, cursor + MAX_PENDING),
    ):
        held.add(position)
        if position > previous + 1:
            ranges.append([previous + 1, position - 1])
        previous = position
    # The watermark is one position, so a held watermark cannot rule out an earlier deferred file.
    unresolved = ahead > cursor and (ahead not in held or bool(ranges))
    return dict(missing_ranges=ranges, rescan_first=bool(skipped or unresolved))


def gap_message(result):
    ranges = result["missing_ranges"]
    summary = ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in ranges)
    if result["rescan_first"]:
        hint = f" · Known gaps {summary}" if summary else f" · Next batch needed: {result['missing']}"
        return "Finish downloading and rescan the original folders before requesting replay" + hint
    label = "batch" if ranges == [[result["missing"], result["missing"]]] else "batches"
    return f"Request {label} {summary} from the publisher if still missing after sync"


def snapshot(
    db, grant: dict, recipient: str, after: str | None = None, *, dependency: list[str] | None = None
) -> dict:
    """Read only the already reconciled epoch. Never admit a new grant on inspection."""
    state = read_stream(
        db, grant, recipient, DEPENDENCY if dependency else SCHEMA, dependency[2] if dependency else None
    )
    if isinstance(state, dict):
        return state
    scope, cursor, dispute, body, pending, ahead, status = state
    if dependency:
        if status != "current":
            return dict(schema=DEPENDENCY, status=status, batch=dispute or cursor + 1)
        return compare(db, scope, grant, cursor, dependency)
    counts = json.loads(body)
    require(head_count(db, scope) == counts["issues"], RECONCILE)
    head = db.execute(
        "SELECT digest FROM progress_batches WHERE scope=? AND position=?", (scope, cursor)
    ).fetchone()
    stamp = team.digest([grant, cursor, head, dispute, pending, ahead])
    before = 2**53
    if after is not None:
        token, _, number = after.partition(".")
        require(
            token == stamp
            and len(number) <= 16
            and number.isascii()
            and number.isdecimal()
            and 0 < int(number) < before,
            STALE,
        )
        before = int(number)
    rows = db.execute(
        """SELECT h.seq,e.body FROM progress_heads h CROSS JOIN progress_events e
        ON e.scope=h.scope AND e.seq=h.seq WHERE h.scope=? AND h.seq<? AND e.position<=?
        ORDER BY h.seq DESC LIMIT ?""",
        (scope, before, cursor, PAGE + 1),
    ).fetchall()
    items = []
    for seq, raw in rows[:PAGE]:
        event = json.loads(raw)
        require(event["project"] == grant["project"] and event["seq"] == seq, RECONCILE)
        items.append({k: event[k] for k in ("key", "seq", "at", "done", "total")})
    return dict(
        schema=SCHEMA,
        project=grant["project"],
        stream=grant["stream"],
        epoch=grant["epoch"],
        status=status,
        cursor=cursor,
        dispute=dispute,
        missing=cursor + 1 if status == "gap" else None,
        **(gap_details(db, scope, cursor, ahead) if status == "gap" else {}),
        counts=dict(**counts, left=counts["total"] - counts["done"]),
        items=items,
        next_after=f"{stamp}.{items[-1]['seq']}" if len(rows) > PAGE else None,
    )


def receiver(path, grant: str, recipient_key: str, inspect: Callable, *, write: bool = False) -> dict:
    return with_grants(
        path, [grant], recipient_key, lambda db, grants, key: inspect(db, grants[0], key), write=write
    )


def with_grants(
    path, files: list[str], recipient_key: str, inspect: Callable, *, write: bool = False
) -> dict:
    return with_recipient(
        path, files, recipient_key, lambda db, grants, key: inspect(db, grants, key[2]), write=write
    )


def with_recipient(
    path, files: list[str], recipient_key: str, inspect: Callable, *, write: bool = False
) -> dict:
    """Keep the same recipient, selected grants and one snapshot through the final check."""
    from .team_grants import load_grant, read_grant

    require(vault.selected(path), "Select an existing protected receiving workspace.")
    inputs = [(file, *load_grant(file)) for file in (Path(name).expanduser() for name in files)]
    grants = [grant for _, _, grant in inputs]
    try:
        recipient = team_crypto.recipient_key(Path(recipient_key).expanduser())
    except (OSError, ValueError):
        raise Error("Check the recipient key and encrypted-team installation.") from None
    with closing(Store(Path(path).expanduser(), read_only=not write, existing=True).db) as db, db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        result = inspect(db, grants, recipient)
        require(
            all(read_grant(file) == raw for file, raw, _ in inputs),
            "Grant changed. Check membership and start again.",
        )
        if (
            "code" in result
            or "plan" in result
            or "groups" in result
            or "items" in result
            or "condition" in result
            or result["status"] == "review"
        ):
            require(min(g["expires"] for g in grants) > time.time(), "Expired progress grant.")
        return result


def command(
    path, grant: str, recipient_key: str, after: str | None, dependency: list[str] | None = None
) -> dict:
    return receiver(
        path,
        grant,
        recipient_key,
        lambda db, local, recipient: snapshot(db, local, recipient, after, dependency=dependency),
    )


def display(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result))
        return
    status = result["status"]
    if "batch" in result:
        print(status.capitalize(), "· Review batch", result["batch"], "· Progress withheld")
        return
    if "condition" in result:
        print(result["local"], "requires", result["target"], "·", result["condition"])
        print("Selected by you ·", result["project"], "·", result["key"], "·", result["stream"])
        if item := result.get("observation"):
            stamp = datetime.fromtimestamp(int(item["at"]), timezone.utc).isoformat()
            label = {
                "future": "Check publisher clock",
                "stale": "Stale",
                "unplanned": "No planned tasks",
                "reported": "Reported",
            }[status]
            counts = f"{item['done']}/{item['total']} tasks" if item["total"] else "No task count"
            print(label, "·", counts, "· Updated", stamp)
        else:
            print("No observation for this issue")
        print("Delivery unknown · Review the condition separately")
        return
    if "items" not in result:
        print(status.capitalize(), "· Progress withheld")
        return
    c = result["counts"]
    print(result["project"], "· Accepted through batch", result["cursor"])
    if status == "gap":
        print("Gap ·", gap_message(result))
    elif status == "conflict":
        print("Conflict · Review batch", result["dispute"])
    else:
        print("Contiguous · The publisher may have newer work")
    print(f"{c['issues']} observed issues · {c['unplanned']} without tasks")
    if c["total"]:
        print(f"{c['done']} of {c['total']} tasks done · {c['left']} left · Delivery unknown")
    else:
        print("No planned tasks in this prefix · Delivery unknown")
    for item in result["items"]:
        print(f"  {item['key']} · {item['done']}/{item['total']} tasks")
    if result["next_after"]:
        print("Continue with --after", result["next_after"])
