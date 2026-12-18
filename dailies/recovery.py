"""Create a consistent SQLite snapshot without migrating or replacing the source."""

import sqlite3
from contextlib import closing
from pathlib import Path

from . import rollouts, sharing, vault, withdrawals
from .storage import SCHEMA_VERSION, Store
from .tracker import require


def snapshot(
    source,
    destination,
    *,
    restore=False,
    withdrawal_checkpoint=None,
    retirement_checkpoint=None,
    retirement_records=None,
    backup_id=None,
    grant_checkpoint=None,
    recipient_blocks=None,
    disabled_grants=None,
):
    require(
        backup_id is None or (restore and vault.archive(source)),
        "A backup ID applies only to a protected archive restore.",
    )
    if recipient_blocks is not None or disabled_grants:
        require(
            restore and grant_checkpoint is not None,
            "Use publisher restrictions with restore and --grant-checkpoint.",
        )
        require(
            not vault.selected(source) and not vault.selected(destination),
            "Recover publisher restrictions only in a regular workspace.",
        )
    require(grant_checkpoint is None or restore, "Grant checkpoints apply only to restores.")
    require(withdrawal_checkpoint is None or restore, "Withdrawal checkpoints apply only to restores.")
    require(retirement_checkpoint is None or restore, "Retirement checkpoints apply only to restores.")
    require(
        retirement_records is None or retirement_checkpoint is not None,
        "Supply a trusted retirement checkpoint with retirement records.",
    )
    if vault.selected(source) or vault.selected(destination):
        from .protected_copy import transfer

        return transfer(
            Path(source).expanduser(),
            Path(destination).expanduser(),
            restore,
            withdrawal_checkpoint,
            retirement_checkpoint,
            retirement_records,
            backup_id=backup_id,
            grant_checkpoint=grant_checkpoint,
        )
    source = Path(source).expanduser().resolve()
    require(source.is_file(), "Choose an existing Dailies database.")
    destination = Path(destination).expanduser()
    require(
        not any(Path(str(destination) + suffix).exists() for suffix in ("", "-wal", "-shm", "-journal")),
        "Choose an unused destination. Existing files are never replaced.",
    )

    def copy(tmp):
        with (
            closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db,
            closing(sqlite3.connect(tmp)) as target,
        ):
            version = db.execute("PRAGMA user_version").fetchone()[0]
            require(
                0 < version <= SCHEMA_VERSION
                and db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'"
                ).fetchone(),
                "Expected a supported Dailies database.",
            )
            db.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
            require(
                target.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
                "Database integrity check failed.",
            )
        if restore:
            store = Store(tmp)
            reconcile(
                store,
                withdrawal_checkpoint,
                retirement_checkpoint,
                retirement_records,
                grant_checkpoint=grant_checkpoint,
                recipient_blocks=recipient_blocks,
                disabled_grants=disabled_grants,
            )

    rollouts.private_file(destination, copy)
    result = {"file": str(destination), "result": "restored" if restore else "backed up"}
    if restore:
        result["publication"] = "paused · review with dailies sharing status"
    return result


def reconcile(
    store,
    withdrawal_checkpoint=None,
    retirement_checkpoint=None,
    retirement_records=None,
    *,
    grant_checkpoint=None,
    recipient_blocks=None,
    disabled_grants=None,
):
    with closing(store.db), store.db:
        store.db.execute("BEGIN IMMEDIATE")
        if grant_checkpoint is not None:
            from . import publisher_recovery

            publisher_recovery.reconcile(store.db, recipient_blocks, disabled_grants, grant_checkpoint)
        if retirement_records is not None:
            from .team_checkpoints import recover_retirements

            recover_retirements(store.db, retirement_records, retirement_checkpoint)
        if retirement_checkpoint is not None:
            from .team_checkpoints import retirement_checkpoint as current_retirements

            require(
                current_retirements(store.db)["checkpoint"] == retirement_checkpoint,
                "Publisher retirement checkpoint mismatch. Choose a matching backup.",
            )
        # SQLite integrity does not establish completeness of derived summaries.
        if store.workspace:
            from .team_matches import clear

            clear(store.db)
        else:
            sharing.pause(store, "restore", "recovery")
        withdrawals.reconcile(store, withdrawal_checkpoint)
        store.rebuild_summaries()
        for (project,) in store.db.execute("SELECT DISTINCT project FROM policy_rollouts").fetchall():
            state = rollouts.current(store.db, project)
            state["recovered"] = True
            state["hold"] = state["hold"] or "Restored database. Apply a trusted rollout with --checkpoint."
            rollouts.replace_state(store, state, store.clock())
