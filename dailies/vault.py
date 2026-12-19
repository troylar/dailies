"""Opt-in SQLCipher storage. The directory is the public database path."""

import importlib
import os
import re
import secrets
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from .tracker import Error, require

BACKENDS = {"darwin": "macOS", "linux": "SecretService"}
SERVICE = "org.dailies.workspace.v1"
LOCKED = (
    "Protected workspace locked. Check the original OS key service, database and protected dependencies."
)


def selected(path):
    return str(path).rstrip("/").lower().endswith(".vault")


def driver():
    """Handle both DB-API exception hierarchies without loading an optional provider."""
    return sys.modules.get("sqlcipher3", sqlite3)


def backend():
    module = BACKENDS[sys.platform]
    return importlib.import_module("keyring.backends." + module).Keyring()


def material(root, create, suffix):
    service = SERVICE + ".backup" if archive(root) else SERVICE
    if create:
        root.mkdir(mode=0o700)
    require(
        root.is_dir()
        and not root.is_symlink()
        and not root.stat().st_mode & 0o077
        and root.stat().st_uid == os.getuid(),
        LOCKED,
    )
    if create:
        file = root / (secrets.token_hex(16) + suffix)
        file.touch(mode=0o600, exist_ok=False)
    else:
        (file,) = root.glob("*" + suffix)
    require(
        re.fullmatch("[0-9a-f]{32}" + re.escape(suffix), file.name)
        and file.is_file()
        and not file.is_symlink()
        and file.stat().st_nlink == 1
        and (create or file.stat().st_size > 0),
        LOCKED,
    )
    ring = backend()
    if create:
        generated = secrets.token_hex(32)
        require(ring.get_password(service, file.stem) is None, LOCKED)
        ring.set_password(service, file.stem, generated)
    key = ring.get_password(service, file.stem)
    require(
        key
        and re.fullmatch("[0-9a-f]{64}", key)
        and (not create or secrets.compare_digest(key, generated)),
        LOCKED,
    )
    return file, key


def archive(path):
    return str(path).lower().endswith(".backup.vault")


def connect(path, *, read_only, timeout, create, schema, suffix=".cipher", offline_id=None):
    if create:
        require(sys.platform in BACKENDS, "Protected workspace creation requires macOS or Linux.")
    root = Path(path).expanduser()
    db = None
    try:
        driver = importlib.import_module("sqlcipher3")
        if offline_id is not None:
            require(read_only and not create and suffix == ".snapshot" and archive(root), LOCKED)
        file, key = material(root, create, suffix)
        uri = file.absolute().as_uri() + ("?mode=ro" if read_only else "?mode=rw")
        if offline_id is not None:
            require(file.stem == offline_id, LOCKED)
            # Only for a stopped snapshot with sidecars excluded by the caller.
            uri += "&immutable=1"
        db = driver.connect(uri, uri=True, timeout=timeout)
        db.set_key(("x'" + key + "'").encode("ascii"))
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA trusted_schema=OFF")
        require(
            db.execute("PRAGMA cipher_status").fetchone() == ("1",)
            and db.execute("PRAGMA temp_store").fetchone() == (2,),
            LOCKED,
        )
        require(db.execute("PRAGMA user_version").fetchone() == (0 if create else schema,), LOCKED)
        if not read_only:
            db.execute("PRAGMA synchronous=FULL")
        return db
    except Exception:
        # Native providers may include sensitive details in exceptions.
        if db is not None:
            db.close()
        raise Error(LOCKED) from None


def create(path):
    from .storage import Store

    root = Path(path).expanduser()
    require(
        root.is_absolute() and selected(root) and not archive(root) and not root.exists(),
        "Choose an unused absolute directory ending in .vault.",
    )
    with closing(Store(root, _create_vault=True).db):
        pass
    with closing(Store(root, read_only=True).db) as db:
        require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], LOCKED)
    print("Protected workspace created. Keep access to the original OS account. Back up before use.")
