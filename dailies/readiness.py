"""Offline inventory for a future protected-store cutover. Never opens a live WAL."""

import json
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from . import hierarchy, vault
from .storage import SCHEMA_VERSION
from .tracker import Error, require

INDEX_ERROR = "malformed database schema (by_parent) - unsafe use of json_extract()"
INDEX_BLOCKER = (
    f"SQLite {sqlite3.sqlite_version} cannot check the Dailies hierarchy index with trusted schema off. "
    "Keep the original. Retry storage-check on the same offline backup with a Python build using newer SQLite."
)


def _index_incompatible(error: Exception) -> bool:
    """Confirm this specific failure on a clean schema before attributing it to SQLite."""
    if not isinstance(error, sqlite3.DatabaseError) or str(error) != INDEX_ERROR:
        return False
    try:
        with closing(sqlite3.connect(":memory:")) as probe:
            probe.execute("PRAGMA trusted_schema=OFF")
            probe.execute("CREATE TABLE summaries(body TEXT, feature TEXT)")
            probe.execute(f"CREATE INDEX by_parent ON summaries({hierarchy.PARENT}, feature)")
    except sqlite3.Error as failure:
        return str(failure) == "unsafe use of json_extract()"
    return False


def inventory(file):
    sides = {}
    for suffix in ("-wal", "-shm", "-journal"):
        path = Path(str(file) + suffix)
        try:
            sides[suffix] = path.lstat().st_size
        except FileNotFoundError:
            continue
    return file.stat(), sides


def inspect(path):
    report = dict(
        ready=False,
        integrity="unchecked",
        schema=None,
        supported_schema=SCHEMA_VERSION,
        blockers=["Automatic cutover and recovery across OS accounts are unavailable."],
    )
    blocks = report["blockers"]
    file = Path(path).expanduser()
    try:
        if file.is_symlink() or not file.is_file():
            blocks.append("Select an existing regular local database file.")
            return report
        before, sides = inventory(file)
        usage = before.st_size + sum(sides.values())
        free = shutil.disk_usage(file.parent).free
        report.update(bytes=usage, free_bytes=free, sidecars=sides, estimated_extra_bytes=usage * 2)
        if free < usage * 2:
            blocks.append("Insufficient estimated space for staging and backup.")
        if sides:
            blocks.append(
                "SQLite sidecars present. Stop writers and check a consistent snapshot. Never remove sidecars manually."
            )
            return report
        with file.open("rb") as src:
            header = src.read(100)
        if len(header) != 100 or header[:16] != b"SQLite format 3\0":
            blocks.append("Unrecognized file. No changes made.")
            return report
        if header[18:20] != b"\x01\x01":
            blocks.append("Check an offline rollback-mode snapshot instead of a WAL database.")
            return report
        with closing(sqlite3.connect(file.absolute().as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("BEGIN")
            report["schema"] = db.execute("PRAGMA user_version").fetchone()[0]
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if report["schema"] != SCHEMA_VERSION or not {"events", "summaries", "metadata"} <= names:
                blocks.append("Expected the current Dailies schema.")
                return report
            ok = db.execute("PRAGMA quick_check(1)").fetchone() == ("ok",)
            report["integrity"] = "quick-check passed" if ok else "failed"
            if not ok:
                blocks.append("SQLite quick check failed.")
        after, current = inventory(file)
        if (
            current
            or not os.path.samestat(before, after)
            or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)
        ):
            report.update(integrity="unchecked", schema=None)
            blocks.append("The file changed during inspection. Retry offline.")
    except (OSError, sqlite3.Error) as error:
        report.update(integrity="unchecked", schema=None)
        blocks.append(
            INDEX_BLOCKER
            if _index_incompatible(error)
            else "Could not inspect the file. Check access, storage and active writers."
        )
    return report


def check_archive(path, backup_id, *, grant_checkpoint=None):
    """Verify only the selected offline archive. Never attempt a restore."""
    root = Path(path).expanduser()
    require(
        root.is_absolute() and vault.archive(root) and not root.is_symlink(),
        "Select an absolute offline .backup.vault directory with DAILIES_DB.",
    )
    failure = "Protected backup check failed. Verify the saved ID, OS key, schema and offline archive. Keep the original."
    if grant_checkpoint is not None:
        failure += " Verify the independent grant checkpoint before retrying."
    try:
        (file,) = root.glob("*.snapshot")
        require(file.stem == backup_id and not file.is_symlink(), failure)
        before, sides = inventory(file)
        require(not sides, failure)
        with closing(
            vault.connect(
                root,
                read_only=True,
                timeout=0,
                create=False,
                schema=SCHEMA_VERSION,
                suffix=".snapshot",
                offline_id=backup_id,
            )
        ) as db:
            db.execute("BEGIN")
            require(not db.execute("PRAGMA cipher_integrity_check").fetchall(), failure)
            require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], failure)
            names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            require({"events", "summaries", "metadata"} <= names, failure)
            if grant_checkpoint is not None:
                from .team_checkpoints import matches_grants

                require(matches_grants(db, grant_checkpoint), failure)
        after, current = inventory(file)
        require(
            not current
            and os.path.samestat(before, after)
            and (before.st_size, before.st_mtime_ns, before.st_ctime_ns)
            == (after.st_size, after.st_mtime_ns, after.st_ctime_ns),
            failure,
        )
    except Exception:
        # Never include provider exceptions, file names or stored values in output.
        raise Error(failure) from None
    result = dict(
        ready=False,
        protected=True,
        backup_id_matches=True,
        schema=SCHEMA_VERSION,
        supported_schema=SCHEMA_VERSION,
        integrity="Protected backup ID matched · SQLite and SQLCipher integrity passed",
        blockers=["Local inspection only. Restore and independent recovery remain unverified."],
    )
    if grant_checkpoint is not None:
        result["grant_checkpoint_matches"] = True
        result["integrity"] += " · Stream grant checkpoint matched"
    return result


def show(path, as_json, *, backup_id=None, grant_checkpoint=None):
    require(
        grant_checkpoint is None or backup_id is not None,
        "Supply --backup-id with --grant-checkpoint for an offline protected backup.",
    )
    report = (
        inspect(path)
        if backup_id is None
        else check_archive(path, backup_id, grant_checkpoint=grant_checkpoint)
    )
    if as_json:
        print(json.dumps(report))
        return
    print("Automatic cutover unavailable ·", report["integrity"])
    if "bytes" in report:
        print(f"{report['bytes']:,} bytes in use · {report['free_bytes']:,} bytes available")
    for reason in report["blockers"]:
        print(" -", reason)
