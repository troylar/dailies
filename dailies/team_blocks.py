"""One-way publisher-local blocks for encrypted team recipients."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .tracker import require

PREFIX = "team-recipient-block-v1:"
SCHEMA = "dailies.team-recipient-block.v1"
BLOCKED = "Recipient key blocked on this publisher. Verify a replacement key before publishing."


def blocked(db: sqlite3.Connection, recipient: str) -> bool:
    """Any matching marker prevents sending, even if its value is damaged."""
    return db.execute("SELECT 1 FROM metadata WHERE key=?", (PREFIX + recipient,)).fetchone() is not None


def permit(db: sqlite3.Connection, recipient: str) -> None:
    """Check inside the same transaction as the publication decision."""
    require(not blocked(db, recipient), BLOCKED)


def command(path: str, recipient_id: str, confirm: str | None) -> dict:
    """Preview or permanently block one exact fingerprint in one regular publisher."""
    from . import team, team_batches, vault
    from .storage import Store

    workspace = Path(path).expanduser()
    require(not vault.selected(workspace), "Select a local publishing workspace.")
    require(team_batches.fingerprint(recipient_id), "Use the full lowercase recipient fingerprint.")
    with closing(Store(workspace, read_only=confirm is None, existing=True).db) as db, db:
        db.execute("BEGIN" if confirm is None else "BEGIN IMMEDIATE")
        source = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()
        require(source and source[0], "Missing publisher identity.")
        token = team.digest([SCHEMA, str(workspace.resolve()), source[0], recipient_id])
        require(confirm is None or confirm == token, "Check the publisher and recipient. Preview again.")
        present = blocked(db, recipient_id)
        changed = confirm is not None and not present
        if changed:
            db.execute("INSERT INTO metadata(key,value) VALUES (?, '1')", (PREFIX + recipient_id,))
    preview = not (present or changed)
    return dict(
        schema=SCHEMA,
        status="preview" if preview else "blocked",
        changed=changed,
        publisher=source[0],
        recipient=recipient_id,
        confirmation=token if preview else None,
    )


def display(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result))
        return
    print(f"{result['status'].capitalize()} · Publisher {result['publisher']}")
    print(f"Recipient {result['recipient']}")
    print(
        "Permanent for this key on this publisher only. Existing copies and other publishers are unaffected."
    )
    if result["confirmation"]:
        print("Verify both IDs independently. Repeat with --confirm", result["confirmation"])
    else:
        print("Save a fresh backup and keep the latest grant-checkpoint separately.")
