"""Compare two local progress positions. A comparison code never grants authority."""

import json
import re
import time
from contextlib import closing
from pathlib import Path

from . import team, team_batches, team_grants, team_outbox, team_progress
from .storage import Store
from .tracker import require

SCHEMA = "dailies.team-compare.v1"
CODE = re.compile(r"dc1-([pr])-([1-9][0-9]{0,3})-([0-9a-f]{32})-([0-9a-f]{64})")
ACTIONS = {
    "ready": "Compare this code privately with the other side.",
    "empty": "No batches recorded here. Check the first batch before comparing.",
    "matched": "Both positions and batch histories match.",
    "ahead": "History matches through the other position. Compare again after sync.",
    "behind": "Check the next batch. Earlier history has not been compared.",
    "different": "Batch histories differ. Review both copies before replay.",
    "wrong-grant": "Check that both sides selected the same grant and epoch.",
    "gap": "Resolve the gap before comparing.",
    "conflict": "Review conflicting batches before comparing.",
    "retired": "Publisher retired. Comparison withheld.",
    "suspended": "Stream suspended. Comparison withheld.",
}


def _tag(grant: dict, role: str, number: int) -> str:
    return team.digest([SCHEMA, grant, role, number])[:32]


def same_grant(grant: dict, expected: re.Match[str]) -> bool:
    return expected[3] == _tag(grant, expected[1], int(expected[2]))


def _compare(db, grant, scope, side, position, expected):
    if expected and not same_grant(grant, expected):
        return {"status": "wrong-grant"}
    require(type(position) is int and 0 <= position <= team_batches.MAX_BATCHES, "Invalid batch position.")
    if not position:
        return {"status": "empty"}
    if side == "receiver":
        # Accepted batch bodies are discarded. Every position must retain its digest.
        count = db.execute(
            """SELECT count(*) FROM progress_batches
               WHERE scope=? AND position BETWEEN 1 AND ?
               AND typeof(position)='integer' AND length(digest)=64
               AND digest NOT GLOB '*[^0-9a-f]*'""",
            (scope, position),
        ).fetchone()[0]
        require(count == position, "Incomplete receiver history. Review the receiver backup.")
    query = (
        "SELECT digest FROM progress_outbox WHERE scope=? AND position=?"
        if side == "publisher"
        else "SELECT digest FROM progress_batches WHERE scope=? AND position=?"
    )

    def stamp(number):
        row = db.execute(query, (scope, number)).fetchone()
        require(
            row and team_batches.fingerprint(row[0]),
            "Missing or invalid batch history. Review the workspace.",
        )
        return team.digest([SCHEMA, number, row[0]])

    current = stamp(position)
    code = f"dc1-{side[0]}-{position}-{_tag(grant, side[0], position)}-{current}"
    result = dict(status="ready", position=position, code=code)
    if expected:
        other = int(expected[2])
        result.update(peer_position=other)
        if other > position:
            result.update(status="behind", next_position=position + 1)
        elif (current if other == position else stamp(other)) != expected[4]:
            return dict(status="different", batch=other)
        elif other < position:
            result.update(status="ahead", matched_through=other)
        else:
            result.update(status="matched", matched_through=position)
    return result


def _publisher(path, grant, expected):
    file = Path(grant).expanduser()
    raw, local = team_grants.load_grant(file)
    scope = team_batches.contract(local)
    if not local["enabled"] or local["expires"] <= time.time():
        return dict(status="suspended")
    store = Store(Path(path).expanduser(), read_only=True, existing=True)
    with closing(store.db) as db, db:
        db.execute("BEGIN")
        _, count = team_outbox.queue_state(store, local, scope, None)
        result = _compare(db, local, scope, "publisher", count, expected)
        require(team_grants.read_grant(file) == raw and local["expires"] > time.time(), team_outbox.CHANGED)
        return result


def parse_expected(side, expect):
    expected = CODE.fullmatch(expect) if expect is not None else None
    if expect is not None:
        require(
            expected and expected[1] != side[0] and int(expected[2]) <= team_batches.MAX_BATCHES,
            "Use a complete comparison code from the opposite side.",
        )
    return expected


def receiver_status(db, grant: dict, scope: str, cursor: int, expected: re.Match[str]) -> str:
    """Compare the accepted prefix in the caller's transaction. Never return a code."""
    return _compare(db, grant, scope, "receiver", cursor, expected)["status"]


def require_match(db, grant, stream, expected):
    """Compare inside the plan reader's existing transaction."""
    status = receiver_status(db, grant, stream.scope, stream.cursor, expected)
    require(status == "matched", f"Receiver comparison failed ({status}). {ACTIONS[status]}")


def command(path: str, side: str, grant: str, recipient_key: str | None, expect: str | None) -> dict:
    """Report this local snapshot only, without opening the exchange folder."""
    require(
        (side == "receiver") == bool(recipient_key),
        "The receiver requires --recipient-key. Omit it on the publisher.",
    )
    expected = parse_expected(side, expect)

    def inspect(db, local, recipient):
        stream = team_progress.read_stream(db, local, recipient, SCHEMA)
        if isinstance(stream, dict):
            return stream
        if stream.status != "current":
            return dict(status=stream.status, batch=stream.dispute or stream.cursor + 1)
        return _compare(db, local, stream.scope, side, stream.cursor, expected)

    result = (
        team_progress.receiver(path, grant, recipient_key, inspect)
        if side == "receiver"
        else _publisher(path, grant, expected)
    )
    return dict(result, schema=SCHEMA, side=side, delivery="unknown")


def display(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result))
        return
    if result["side"] == "publisher" and result["status"] == "behind":
        print("Publisher behind. Confirm the authoritative tracker before publishing again.")
    else:
        print(ACTIONS[result["status"]])
    if "position" in result:
        label = "Queued" if result["side"] == "publisher" else "Accepted"
        print(label, "through batch", result["position"])
    if "peer_position" in result:
        print("Other copy through batch", result["peer_position"])
    if batch := result.get("next_position") or result.get("batch"):
        print("Review batch", batch)
    if "code" in result:
        print(result["code"])
    print("Local comparison only · Delivery unknown")
