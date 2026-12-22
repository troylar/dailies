"""Convert only an offline local snapshot into a new encrypted recovery archive."""

import os
import shutil
from contextlib import closing
from pathlib import Path

from . import (
    artifacts,
    dashboards,
    decisions,
    discussions,
    hook_pauses,
    hook_scope,
    inbox,
    live_tools,
    projects,
    protected_copy,
    readiness,
    sharing,
    sources,
    status_updates,
    team_batches,
    vault,
)
from .storage import SCHEMA_VERSION, Store
from .tracker import Error, require

INVALID = "Choose a trusted, offline schema 6 Dailies backup. Stop writers and create a fresh snapshot."


def tables(db):
    rows = db.execute("PRAGMA original.table_list").fetchall()
    require(all(row[2] == "table" for row in rows), INVALID)
    require(not db.execute("SELECT 1 FROM original.sqlite_master WHERE type='trigger'").fetchone(), INVALID)
    names = {row[1] for row in rows} - {"sqlite_schema"}
    if "progress_grants" in names or "progress_outbox" in names:
        # The exact table-set and column checks below require the complete pair.
        team_batches.publisher_tables(db)
    if "sharing_pauses" in names:
        sharing.ensure_table(db)
    if "hook_acceptances" in names:
        hook_scope.ensure_acceptances(db)
    if "hook_pauses" in names:
        hook_pauses.ensure_table(db)
    if "hook_notes" in names:
        hook_scope.ensure_table(db)
    if "file_blobs" in names:
        artifacts.ensure_blobs(db)
    if "dashboards" in names:
        dashboards.ensure(db)
    if "inbox_profiles" in names:
        inbox.ensure(db)
    if "messages" in names:
        discussions.ensure(db)
    if "file_versions" in names:
        artifacts.ensure_versions(db)
    if "attachments" in names:
        artifacts.ensure_table(db)
    if "decisions" in names:
        decisions.ensure_table(db)
    if "project_registry" in names:
        projects.ensure_tables(db)
    if "received_updates" in names:
        status_updates.ensure_table(db)
    if "source_checks" in names:
        sources.ensure_table(db)
    if "live_tools" in names:
        live_tools.ensure_tables(db)
    if "live_tool_receipts" in names:
        live_tools.ensure_receipts(db)
    local = {row[0] for row in db.execute("SELECT name FROM main.sqlite_master WHERE type='table'")}
    require(local == names, INVALID)
    # Match stored definitions as data only. Earlier snapshots may omit an
    # application index, but must never supply an extra or redefined one.
    unexpected = db.execute(
        """SELECT name, tbl_name, sql FROM original.sqlite_master WHERE type='index'
           EXCEPT
           SELECT name, tbl_name, sql FROM main.sqlite_master WHERE type='index'
           LIMIT 1"""
    ).fetchone()
    require(unexpected is None, INVALID)
    return sorted(local)


def copy(source, destination):
    with closing(Store(destination, _create_vault=True, _staged=True).db) as db:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("ATTACH DATABASE ? AS original KEY ''", (source.absolute().as_uri() + "?mode=ro",))
        with db:
            db.execute("BEGIN")
            require(db.execute("PRAGMA original.user_version").fetchone() == (SCHEMA_VERSION,), INVALID)
            for name in tables(db):
                # These identifiers come only from the fresh application's schema.
                target = db.execute(f'PRAGMA main.table_xinfo("{name}")').fetchall()
                legacy = db.execute(f'PRAGMA original.table_xinfo("{name}")').fetchall()
                require(target == legacy, INVALID)
                db.execute(f'DELETE FROM main."{name}"')
                db.execute(f'INSERT INTO main."{name}" SELECT * FROM original."{name}" ORDER BY rowid')
            require(db.execute("SELECT value FROM main.metadata WHERE key='source'").fetchone(), INVALID)
            expected = protected_copy.fingerprint(db, "original")
        db.execute("DETACH DATABASE original")
    return expected


def convert(snapshot, directory):
    source = Path(snapshot).expanduser()
    destination = Path(directory).expanduser()
    require(
        vault.archive(destination)
        and destination.is_absolute()
        and not destination.exists()
        and not vault.selected(destination.parent),
        "Choose an unused absolute .backup.vault directory outside any workspace.",
    )
    report = readiness.inspect(source)
    require(readiness.INDEX_BLOCKER not in report["blockers"], readiness.INDEX_BLOCKER)
    require(report["integrity"] == "quick-check passed" and not vault.selected(source), INVALID)
    try:
        before, sides = readiness.inventory(source)
        require(
            not sides and shutil.disk_usage(destination.parent).free >= 2 * before.st_size,
            "Check staging space and stop writers.",
        )
        expected = copy(source, destination)
        after, sides = readiness.inventory(source)
        require(
            not sides
            and os.path.samestat(before, after)
            and before.st_mtime_ns == after.st_mtime_ns
            and before.st_size == after.st_size,
            INVALID,
        )
        archive_id = protected_copy.finish(destination, expected, False)
    except Exception:
        raise Error(
            "Conversion stopped. Check schema, key access, writers and destination space. Keep the original."
        ) from None
    return {"file": str(destination), "result": "converted", "protected": True, "backup_id": archive_id}
