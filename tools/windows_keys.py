"""Disposable Windows CI only. Never open a user workspace or accept a key or path."""

import os
import secrets
import sys
from contextlib import closing, contextmanager
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory

ACCOUNT = "dailies-ci"
MARKER = "Synthetic handoff 557"


def require_runner():
    if not (
        __debug__
        and sys.flags.isolated
        and sys.platform == "win32"
        and os.getenv("GITHUB_ACTIONS") == "true"
        and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted"
    ):
        raise SystemExit("Requires isolated Python with assertions on a disposable hosted Windows runner.")


def backend():
    require_runner()
    from keyring.backends.Windows import WinVaultKeyring

    ring = WinVaultKeyring()
    ring.persist = "local machine"
    return ring


@contextmanager
def temporary_key(ring):
    service = "org.dailies.ci." + secrets.token_hex(24)
    assert ring.get_password(service, ACCOUNT) is None
    try:
        ring.set_password(service, ACCOUNT, secrets.token_hex(32))
        yield service
    finally:
        if ring.get_password(service, ACCOUNT) is not None:
            ring.delete_password(service, ACCOUNT)
        assert ring.get_password(service, ACCOUNT) is None


def probe(service, path, action, source=None):
    """Only the random service name crosses processes. Fetch key material here."""
    import sqlcipher3

    key = backend().get_password(service, ACCOUNT)
    if action == "missing":
        assert key is None
        return
    assert key and len(key) == 64
    uri = path.as_uri() + ("?mode=rwc" if action in ("create", "backup") else "?mode=ro")
    with closing(sqlcipher3.connect(uri, uri=True)) as db:
        db.set_key(("x'" + key + "'").encode("ascii"))
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA trusted_schema=OFF")
        if action == "wrong":
            try:
                db.execute("SELECT * FROM synthetic").fetchall()
            except sqlcipher3.DatabaseError as error:
                assert "not a database" in str(error).lower()
                return
            raise AssertionError("Replacement key unexpectedly read the old database")
        if action == "backup":
            assert source
            original = backend().get_password(source, ACCOUNT)
            assert original and original != key
            db.execute(
                "ATTACH DATABASE ? AS original KEY ?",
                (path.with_name("active").as_uri() + "?mode=ro", "x'" + original + "'"),
            )
            db.execute("SELECT sqlcipher_export('main','original')").fetchall()
            db.execute("DETACH DATABASE original")
        if action == "create":
            db.execute("CREATE TABLE synthetic (message TEXT)")
            db.execute("INSERT INTO synthetic VALUES (?)", (MARKER,))
            db.commit()
        assert db.execute("SELECT * FROM synthetic").fetchall() == [(MARKER,)]
        assert db.execute("PRAGMA cipher_status").fetchone() == ("1",)
        assert not db.execute("PRAGMA cipher_integrity_check").fetchall()
    assert MARKER.encode() not in path.read_bytes()


def child(service, path, action, source=None):
    job = get_context("spawn").Process(target=probe, args=(service, path, action, source))
    job.start()
    job.join(30)
    if job.is_alive():
        job.kill()
        job.join()
        raise TimeoutError("Windows key check timed out")
    assert job.exitcode == 0, f"Windows key check failed during {action}"


class Interrupted(Exception):
    """Exercise cleanup when a check stops early."""


def exercise():
    require_runner()
    ring = backend()
    with TemporaryDirectory() as folder:
        root = Path(folder)
        active, backup = root / "active", root / "backup"
        try:
            with temporary_key(ring) as interrupted:
                raise Interrupted
        except Interrupted:
            child(interrupted, active, "missing")
        with temporary_key(ring) as first, temporary_key(ring) as second:
            child(first, active, "create")
            child(first, active, "read")
            child(second, backup, "backup", first)
            child(second, backup, "read")
            child(first, backup, "wrong")
            child(second, active, "wrong")
            ring.delete_password(first, ACCOUNT)
            child(first, active, "missing")
            ring.set_password(first, ACCOUNT, secrets.token_hex(32))
            child(first, active, "wrong")
            ring.delete_password(first, ACCOUNT)
            child(first, active, "missing")
            child(second, backup, "read")
        for service in (first, second):
            child(service, active, "missing")
    print("Windows synthetic key checks passed across processes, replacement, removal and cleanup")


if __name__ == "__main__":
    exercise()
