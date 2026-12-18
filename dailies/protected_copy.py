"""Create or restore a verified encrypted snapshot inside an unused private directory."""

import hashlib
import os
from contextlib import closing

from . import recovery, vault
from .storage import SCHEMA_VERSION, Store
from .tracker import Error, require


def fingerprint(db, schema):
    """Stream the logical tables, independent of page layout or SQLCipher keys."""
    digest = hashlib.sha256()
    for (table,) in db.execute(f"SELECT name FROM {schema}.sqlite_master WHERE type='table' ORDER BY name"):
        digest.update(repr(table).encode())
        name = table.replace('"', '""')
        for row in db.execute(f'SELECT * FROM {schema}."{name}" ORDER BY rowid'):
            digest.update(repr(row).encode())
    return digest.digest()


class _WrongBackup(Exception):
    """An operator selected a different valid archive."""


def copy(
    source,
    destination,
    restore,
    withdrawal_checkpoint,
    retirement_checkpoint,
    retirement_records,
    backup_id,
    grant_checkpoint,
    evidence: dict[str, str] | None,
):
    source_file, key = vault.material(source, False, ".snapshot" if restore else ".cipher")
    if backup_id is not None and backup_id != source_file.stem:
        raise _WrongBackup
    with closing(
        vault.connect(
            destination, read_only=False, timeout=8, create=True, schema=SCHEMA_VERSION, suffix=".staged"
        )
    ) as db:
        db.execute(
            "ATTACH DATABASE ? AS original KEY ?",
            (source_file.absolute().as_uri() + "?mode=ro", "x'" + key + "'"),
        )
        with db:
            db.execute("BEGIN")
            require(
                db.execute("PRAGMA original.user_version").fetchone() == (SCHEMA_VERSION,), vault.LOCKED
            )
            require(db.execute("PRAGMA original.integrity_check").fetchall() == [("ok",)], vault.LOCKED)
            expected = fingerprint(db, "original")
            db.execute("SELECT sqlcipher_export('main','original')").fetchall()
            db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        db.execute("DETACH DATABASE original")
    published_id = finish(
        destination,
        expected,
        restore,
        withdrawal_checkpoint,
        retirement_checkpoint,
        retirement_records,
        grant_checkpoint=grant_checkpoint,
        evidence=evidence,
    )
    return source_file.stem if restore else published_id


def finish(
    destination,
    expected,
    restore,
    withdrawal_checkpoint=None,
    retirement_checkpoint=None,
    retirement_records=None,
    *,
    grant_checkpoint=None,
    evidence: dict[str, str] | None = None,
):
    store = Store(destination, _staged=True)
    with closing(store.db) as db:
        require(
            not db.execute("PRAGMA cipher_integrity_check").fetchall()
            and db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            and fingerprint(db, "main") == expected,
            vault.LOCKED,
        )
        if evidence is not None:
            evidence.update(recovery.backup_checkpoints(db))
    if restore:
        recovery.reconcile(
            Store(destination, _staged=True),
            withdrawal_checkpoint,
            retirement_checkpoint,
            retirement_records,
            grant_checkpoint=grant_checkpoint,
        )
    with closing(Store(destination, _staged=True).db) as db:
        require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], vault.LOCKED)
    (staged,) = destination.glob("*.staged")
    publish(staged, staged.with_suffix(".cipher" if restore else ".snapshot"))
    return staged.stem


def publish(staged, final):
    # Both names use the same random ID in the private directory created
    # exclusively for this attempt. Never leave two links to one SQLite file.
    require(not os.path.lexists(final) and staged.stat().st_nlink == 1, vault.LOCKED)
    with staged.open("rb") as data:
        os.fsync(data.fileno())
    os.rename(staged, final)


def transfer(
    source,
    destination,
    restore,
    withdrawal_checkpoint=None,
    retirement_checkpoint=None,
    retirement_records=None,
    *,
    backup_id=None,
    grant_checkpoint=None,
    include_checkpoints: bool = False,
):
    require(
        vault.selected(source)
        and vault.selected(destination)
        and vault.archive(source) == restore
        and vault.archive(destination) != restore,
        "Use a .vault workspace and a separate .backup.vault backup. Plaintext conversion is disabled.",
    )
    require(
        destination.is_absolute()
        and not destination.exists()
        and source.resolve() not in destination.resolve().parents,
        "Choose an unused absolute destination outside the source.",
    )
    evidence: dict[str, str] = {}
    try:
        archive_id = copy(
            source,
            destination,
            restore,
            withdrawal_checkpoint,
            retirement_checkpoint,
            retirement_records,
            backup_id,
            grant_checkpoint,
            evidence if include_checkpoints else None,
        )
    except _WrongBackup:
        raise Error(
            "The selected archive does not match the saved backup ID. Check the recovery record."
        ) from None
    except Exception:
        raise Error(
            "Encrypted copy failed. Keep the original. Check key access, schema, integrity, withdrawal receipts, publisher retirements, stream grants and space."
        ) from None
    return {
        "file": str(destination),
        "result": "restored" if restore else "backed up",
        "protected": True,
        "backup_id": archive_id,
        **evidence,
    }
