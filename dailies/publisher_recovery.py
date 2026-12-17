"""Reapply only restrictions in the private, uncommitted publisher restore."""

import re
import sqlite3
from pathlib import Path

from . import team, team_batches, team_blocks, team_grants
from .tracker import require

MAX_BLOCKS = 100_000
MAX_GRANTS = 1_024
HEADER = b"dailies.recipient-blocks.v1\n"
INVALID = "Invalid recipient block records. Check the publisher and the saved file."


def header(source: str) -> bytes:
    """Bind the export to a publisher without including the trusted checkpoint."""
    return HEADER + team.digest(["recipient-blocks-v1", source]).encode("ascii") + b"\n"


def _blocks(db: sqlite3.Connection, source: str, path: str) -> None:
    prefix = header(source)
    raw = team.read_regular(Path(path).expanduser(), len(prefix) + MAX_BLOCKS * 65)
    require(raw.startswith(prefix), INVALID)
    previous = b""
    for offset in range(len(prefix), len(raw), 65):
        line = raw[offset : offset + 65]
        require(re.fullmatch(rb"[a-f0-9]{64}\n", line) and line > previous, INVALID)
        previous = line
        db.execute(
            "INSERT OR IGNORE INTO metadata VALUES (?, '1')",
            (team_blocks.PREFIX + line[:-1].decode("ascii"),),
        )
    count = db.execute(
        "SELECT count(*) FROM metadata WHERE key GLOB ?", (team_blocks.PREFIX + "*",)
    ).fetchone()[0]
    require(count * 65 == len(raw) - len(prefix), INVALID)


def _suspensions(db: sqlite3.Connection, source: str, paths: list[str]) -> None:
    require(len(paths) <= MAX_GRANTS, "Too many disabled grants.")
    tables = db.execute(
        "SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN ('progress_grants','progress_outbox')"
    ).fetchone()[0]
    require(tables != 1, "Incomplete publisher storage. Check the backup.")
    team_batches.publisher_tables(db)
    seen = set()
    for path in paths:
        _, grant = team_grants.load_grant(Path(path).expanduser())
        scope = team_batches.contract(grant)
        require(
            grant["source"] == source and not grant["enabled"],
            "Use disabled grants for this publisher only.",
        )
        require(scope not in seen, "Supply one disabled decision per stream.")
        seen.add(scope)
        new = (grant["epoch"], team.digest(grant))
        old = db.execute("SELECT epoch,digest FROM progress_grants WHERE scope=?", (scope,)).fetchone()
        require(
            old is None or old == new or (team_batches.positive(old[0]) and old[0] < new[0]),
            "A disabled grant is stale or conflicts with the backup.",
        )
        db.execute("INSERT OR REPLACE INTO progress_grants VALUES (?,?,?)", (scope, *new))


def reconcile(
    db: sqlite3.Connection, blocks: str | None, disabled: list[str] | None, expected: str
) -> None:
    """Require the exact resulting workspace decision set before the restore can commit."""
    from .team_checkpoints import grant_checkpoint

    source = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()
    require(source and source[0], "Missing workspace identity.")
    if blocks is not None:
        _blocks(db, source[0], blocks)
    if disabled:
        _suspensions(db, source[0], disabled)
    require(
        grant_checkpoint(db)["checkpoint"] == expected,
        "Stream grant checkpoint mismatch. Verify the approved backup and grant decisions.",
    )
