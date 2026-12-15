"""Developer-only SQLCipher exercise. No user paths, persistent keys or live databases."""

import os
import secrets
import shutil
import sqlite3
from contextlib import closing
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory

import sqlcipher3

from dailies.storage import SCHEMA_VERSION, Store

MARKER = "Synthetic invitation 49108"


def unlock(path, key):
    connection = sqlcipher3.connect(str(path), timeout=0)
    connection.set_key(key)
    connection.execute("PRAGMA temp_store=MEMORY")
    assert connection.execute("PRAGMA temp_store").fetchone() == (2,)
    return connection


def fingerprint(db):
    names = db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
    return {
        name: db.execute('SELECT * FROM "' + name.replace('"', '""') + '" ORDER BY rowid').fetchall()
        for (name,) in names
    }


def check(path, key, expected):
    with closing(unlock(path, key)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)
        assert db.execute("PRAGMA cipher_status").fetchone() == ("1",)
        assert not db.execute("PRAGMA cipher_integrity_check").fetchall()
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert fingerprint(db) == expected


def stage(source, target, key):
    with closing(unlock(target, key)) as db:
        db.execute("ATTACH DATABASE ? AS legacy KEY ''", (str(source),))
        assert db.execute("PRAGMA legacy.user_version").fetchone() == (SCHEMA_VERSION,)
        db.execute("SELECT sqlcipher_export('main','legacy')").fetchall()
        db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        db.execute("DETACH DATABASE legacy")


def interrupt(staged, active, after):
    if after:
        os.replace(staged, active)
    os._exit(71)


def child(fn, args, code=0):
    process = get_context("spawn").Process(target=fn, args=args)
    process.start()
    process.join(30)
    if process.is_alive():
        process.kill()
        process.join()
    assert process.exitcode == code


def reject(db, error, statement, message="not a database"):
    try:
        db.execute(statement).fetchall()
    except error as exc:
        assert message in str(exc).lower()
        return
    raise AssertionError("Unexpected database access")


def writer_drill(path, key):
    with closing(unlock(path, key)) as db, closing(unlock(path, key)) as other:
        for mode, suffix in (("delete", "-journal"), ("wal", "-wal")):
            assert db.execute("PRAGMA journal_mode=" + mode).fetchone() == (mode,)
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE events SET event=?", (MARKER * 200,))
            reject(other, sqlcipher3.OperationalError, "BEGIN IMMEDIATE", "locked")
            side = Path(str(path) + suffix)
            if mode == "wal":
                db.commit()
            assert side.stat().st_size > 0
            assert MARKER.encode() not in side.read_bytes()
            db.rollback()


def exercise():
    with TemporaryDirectory() as root:
        source, active, staged, backup = (Path(root) / n for n in ("fixture", "active", "stage", "backup"))
        store = Store(source)
        with closing(store.db):
            store.write("APP-1", "plan", "Sam", title=MARKER, project="Example")
            store.write("APP-1", "add", "Sam", name="Approve")
            store.write("APP-1", "wait", "Sam", id=1, detail="Check draft", on="Riley")
            store.write("APP-1", "decision", "Sam", add="Keep the existing link")
            store.write("APP-1", "roadmap", "Sam", priority="P1", rank=300)
            old = fingerprint(store.db)
        original, separate = secrets.token_hex(32).encode(), secrets.token_hex(32).encode()
        stage(source, active, original)
        stage(source, backup, separate)
        child(check, (backup, separate, old))
        store = Store(source)
        with closing(store.db):
            store.write("APP-1", "note", "Sam", detail="Revision two")
            new = fingerprint(store.db)
        assert old != new
        stage(source, staged, original)
        child(check, (staged, original, new))
        child(interrupt, (staged, active, False), 71)
        child(check, (active, original, old))
        child(interrupt, (staged, active, True), 71)
        child(check, (active, original, new))
        for path in (active, backup):
            assert MARKER.encode() not in path.read_bytes()
            with closing(sqlite3.connect(path)) as plain:
                reject(plain, sqlite3.DatabaseError, "SELECT count(*) FROM events")
        with closing(unlock(active, separate)) as wrong:
            reject(wrong, sqlcipher3.DatabaseError, "SELECT count(*) FROM events")
        writer_drill(active, original)
        restored = Path(root) / "restored"
        shutil.copyfile(backup, restored)
        child(check, (restored, separate, old))
        child(check, (backup, separate, old))
        print("Synthetic storage rehearsal passed")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled.")
    exercise()
