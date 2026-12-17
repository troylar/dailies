"""Inspect selected grant files against one local publisher snapshot."""

import json
import time
from contextlib import closing
from pathlib import Path

from . import team, team_batches, team_blocks, team_grants, vault
from .storage import Store
from .tracker import Error, require

MAX_FILES = 1024
SCHEMA = "dailies.team-grant-inventory.v1"


def _candidate(name, index):
    try:
        _, grant = team_grants.load_grant(Path(name).expanduser())
        scope = team_batches.contract(grant)
        return scope, team.digest(grant), grant
    except (ValueError, RuntimeError):
        raise Error(f"Check grant file {index}. Select a readable local grant YAML file.") from None


def inventory(path, recipient_id, grant):
    """Count every recorded stream. Only exact current matches disclose selected metadata."""
    require(not vault.selected(path), "Select a local publishing workspace.")
    require(team_batches.fingerprint(recipient_id), "Use the full lowercase recipient fingerprint.")
    require(0 < len(grant) <= MAX_FILES, f"Select 1 to {MAX_FILES} local grant files.")
    # Complete file I/O before taking a snapshot so slow files never hold a read transaction.
    candidates = [_candidate(name, i) for i, name in enumerate(grant, 1)]
    matched = set()
    unrelated = 0
    unmatched = []
    items = []
    with closing(Store(Path(path).expanduser(), read_only=True, existing=True).db) as db, db:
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
