"""Local evidence kept out of the event stream and shared reports."""

import hashlib
import json
import os
import stat
import uuid
from pathlib import Path

from . import privacy
from .tracker import require

LIMIT = 10 * 1024 * 1024
TOPIC = "dailies.attachment.v1"


def ensure_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS attachments(
        id TEXT PRIMARY KEY,feature TEXT NOT NULL, name TEXT NOT NULL,
        digest TEXT NOT NULL, content BLOB NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS attachment_issue ON attachments(feature)")


def listing(db, key):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='attachments'").fetchone():
        return []
    rows = db.execute(
        "SELECT id,name,digest,length(content) FROM attachments WHERE feature=? ORDER BY rowid DESC", (key,)
    )
    return [dict(id=i, name=name, sha256=digest, bytes=size) for i, name, digest, size in rows]


def prepare(add):
    path = Path(add)
    name = path.name
    require(
        name.isprintable() and len(name) <= 240 and stat.S_ISREG(path.lstat().st_mode),
        "Choose a regular file with a short name.",
    )
    privacy.screen(name, "filename")
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    with os.fdopen(os.open(path, flags), "rb") as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "Choose a regular file.")
        body = stream.read(LIMIT + 1)
    require(0 < len(body) <= LIMIT, "Attach a nonempty file up to 10 MiB.")
    return name, body


def change(db, key, add=None, remove=None, **_):
    ensure_table(db)
    if remove:
        deleted = db.execute("DELETE FROM attachments WHERE id=? AND feature=?", (remove, key))
        require(deleted.rowcount, "Unknown attachment on this issue.")
        return dict(action="removed", attachment=remove)
    require(add and len(listing(db, key)) < 50, "Choose a file. Keep at most 50 attachments per issue.")
    name, body = add
    uid = uuid.uuid4().hex
    db.execute(
        "INSERT INTO attachments VALUES (?,?,?,?,?)",
        (uid, key, name, hashlib.sha256(body).hexdigest(), body),
    )
    return dict(action="added", attachment=uid)


def read(db, key, get, output, as_json):
    items = listing(db, key)
    require(bool(get) == bool(output), "Use --get ID with --output FILE.")
    if get:
        require(any(item["id"] == get for item in items), "Unknown attachment on this issue.")
        row = db.execute(
            "SELECT digest,content FROM attachments WHERE feature=? AND id=?", (key, get)
        ).fetchone()
        require(row and hashlib.sha256(row[1]).hexdigest() == row[0], "Attachment changed or unavailable.")
        with os.fdopen(os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
            stream.write(row[1])
        items = [item for item in items if item["id"] == get]
    if as_json:
        print(json.dumps(items))
    else:
        print("Local attachments ·", len(items))
        for item in items:
            print(item["id"], item["name"], item["bytes"], "bytes")
