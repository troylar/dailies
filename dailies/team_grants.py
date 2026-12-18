"""Prepare one new publisher grant or compare a recipient copy without enrollment."""

import json
import time
import uuid
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

from . import (
    kits,
    policy,
    rollouts,
    sharing,
    team,
    team_batches,
    team_blocks,
    team_checkpoints,
    team_crypto,
    vault,
)
from .storage import Store
from .tracker import Error, require

SCHEMA = "dailies.team-grant.v1"
READ = "Cannot read the grant. Select a regular UTF-8 YAML file."
EXPIRED = "Choose an enabled grant with a future expiration."


def _summary(grant: dict, status: str) -> dict:
    return dict(
        schema=SCHEMA,
        status=status,
        role="publisher" if status == "prepared" else "receiver",
        project=grant["project"],
        exchange=grant["exchange"],
        stream=grant["stream"],
        epoch=grant["epoch"],
        expires=grant["expires"],
        digest=team.digest(grant),
        **({"allow_pipe": True} if grant.get("allow_pipe") else {}),
        **({"plan_issue": grant["plan_issue"]} if "plan_issue" in grant else {}),
    )


def _publisher(store: Store, project: str, generation: int | None = None) -> tuple[int, str]:
    version = sharing.permit(store, generation)
    db = store.db
    plan = db.execute(
        """SELECT json_extract(event,'$.kind'),json_extract(event,'$.project'),
                json_extract(event,'$.key'),feature FROM events
                WHERE feature=(SELECT feature FROM summaries WHERE project=? LIMIT 1)
                ORDER BY seq LIMIT 1""",
        (project,),
    ).fetchone()
    require(
        plan and plan[:2] == ("plan", project) and plan[2] == plan[3],
        "Choose a local project with a matching issue plan.",
    )
    source = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()
    require(source, "Missing publisher identity.")
    return version, source[0]


def prepare(
    path: str,
    project: str,
    exchange: str,
    signing_key: str,
    recipients: str,
    expires: date,
    output: str,
    plan_issue: str | None = None,
    allow_pipe: bool = False,
) -> dict:
    """Write a new local YAML file, expiring at 00:00 UTC on the selected date."""
    workspace = Path(path).expanduser()
    require(not vault.selected(workspace), "Select a regular publishing workspace.")
    expiration = int(datetime(expires.year, expires.month, expires.day, tzinfo=timezone.utc).timestamp())
    require(expiration > time.time(), EXPIRED)
    try:
        signer = kits.sealing_key(Path(signing_key).expanduser())
        audience = team_crypto.recipient_list(Path(recipients).expanduser())[1]
    except (OSError, ValueError, OverflowError):
        raise Error(
            "Check the publisher signing key, recipient list and encrypted-team installation."
        ) from None
    require(len(audience) == 1, "Choose exactly one recipient for this stream.")
    store = Store(workspace, existing=True)
    with closing(store.db) as db:
        with db:
            db.execute("BEGIN")
            generation, source = _publisher(store, project)
            team_blocks.permit(db, next(iter(audience)))
        grant = dict(
            format=team_batches.FORMAT,
            exchange=exchange,
            source=source,
            stream=str(uuid.uuid4()),
            project=project,
            epoch=1,
            public_key=signer.public_key().public_bytes_raw().hex(),
            recipient=next(iter(audience)),
            expires=expiration,
            enabled=True,
        )
        if allow_pipe:
            grant["allow_pipe"] = True
        if plan_issue is not None:
            require(
                db.execute(
                    "SELECT 1 FROM summaries WHERE feature=? AND project=?", (plan_issue, project)
                ).fetchone(),
                "Select a plan issue in the granted project.",
            )
            grant["plan_issue"] = plan_issue
        team_batches.contract(grant)
        data = yaml.safe_dump(grant, sort_keys=False).encode()
        require(policy.load_yaml(data.decode()) == grant, "Project cannot be represented in grant YAML.")

        def stage(tmp: Path) -> None:
            tmp.write_bytes(data)
            # Serialize only the final check and atomic link against publisher holds.
            db.execute("BEGIN IMMEDIATE")
            require(
                _publisher(store, project, generation)[1] == source, "Publisher changed. Prepare again."
            )
            team_blocks.permit(db, grant["recipient"])
            require(expiration > time.time(), EXPIRED)

        try:
            with db:
                rollouts.private_file(output, stage)
        except FileExistsError:
            raise Error("Grant output already exists. Choose a new local file.") from None
        except OSError:
            raise Error(
                "Cannot create the grant. Choose a writable local directory with hard links."
            ) from None
    return _summary(grant, "prepared")


def read_grant(path: Path) -> bytes:
    try:
        return team.read_regular(path, team.MAX_TRUST)
    except (OSError, ValueError):
        raise Error(READ) from None


def load_grant(file: Path) -> tuple[bytes, dict]:
    raw = read_grant(file)
    try:
        local = policy.load_yaml(raw.decode())
    except (ValueError, OverflowError):
        raise Error(READ) from None
    return raw, local


def check(path: str, grant: str, recipient_key: str, expect: str) -> dict:
    """Compare a pinned semantic digest, recipient and stored membership without admitting a grant."""
    workspace = Path(path).expanduser()
    require(vault.selected(workspace), "Select an existing protected receiving workspace.")
    file = Path(grant).expanduser()
    raw, local = load_grant(file)
    scope = team_batches.contract(local)
    require(team.digest(local) == expect, "Grant differs from the expected digest. Verify independently.")
    require(local["enabled"] and time.time() < local["expires"] < 253402300800, EXPIRED)
    try:
        recipient = team_crypto.recipient_key(Path(recipient_key).expanduser())[2]
    except (ValueError, OSError):
        raise Error("Check the recipient key and encrypted-team installation.") from None
    require(recipient == local["recipient"], "This grant names another recipient.")
    with closing(Store(workspace, read_only=True).db) as db, db:
        db.execute("BEGIN")
        require(
            not team_checkpoints.is_retired(db, local["exchange"], local["public_key"]),
            "This publisher is retired on the receiver.",
        )
        current = None
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='progress_streams'"
        ).fetchone():
            current = db.execute(
                "SELECT epoch,grant_hash FROM progress_streams WHERE scope=?", (scope,)
            ).fetchone()
        require(
            not current or current == (local["epoch"], expect),
            "The receiver has a different grant. Review membership separately.",
        )
        require(
            read_grant(file) == raw and time.time() < local["expires"],
            "Grant changed or expired. Check again.",
        )
    return _summary(local, "matched")


def display(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result))
        return
    expires = datetime.fromtimestamp(result["expires"], timezone.utc)
    print(
        f"{result['role'].capitalize()} · {result['status'].capitalize()} · {result['project']} · {result['exchange']}"
    )
    print(f"Stream {result['stream']} · Epoch {result['epoch']}")
    print(f"Expires {expires:%Y-%m-%d %H:%M:%S} UTC")
    if "plan_issue" in result:
        print("Plan details enabled ·", result["plan_issue"])
    if result.get("allow_pipe"):
        print("Routes · folders and process pipes")
    print("Grant digest", result["digest"])
    print("Verify independently · No enrollment or transfer")
