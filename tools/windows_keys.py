"""Disposable Windows CI only. Never open a user workspace or accept a key or path."""

import base64
import json
import os
import secrets
import subprocess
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


def check_acl(directory: bool, protected: bool, grants: list[list]) -> None:
    """Require CPython 3.13's private directory grants or their exact file inheritance."""
    assert protected is directory
    flags = 3 if directory else 16  # Object + container inheritance, or inherited file ACE.
    expected = [[sid, 0, flags, 0x1F01FF] for sid in ("S-1-5-18", "S-1-5-32-544", "S-1-3-4")]
    assert sorted(grants) == sorted(expected), "Unexpected Windows access list"


_READ_ACL = r"""
$ErrorActionPreference = "Stop"
trap {
    [Console]::Error.WriteLine("ACL inspection failed at line {0} ({1})", $_.InvocationInfo.ScriptLineNumber, $_.Exception.GetType().Name)
    exit 1
}
$acl = Get-Acl -LiteralPath $env:DAILIES_DRILL_FILE
$raw = [System.Security.AccessControl.RawSecurityDescriptor]::new($acl.GetSecurityDescriptorBinaryForm(), 0)
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
if ($raw.Owner.Value -notin @($user, "S-1-5-32-544")) { throw "Unexpected file owner" }
$entries = foreach ($ace in $raw.DiscretionaryAcl) {
    ,@($ace.SecurityIdentifier.Value, [int]$ace.AceType, [int]$ace.AceFlags, $ace.AccessMask)
}
@{protected=$acl.AreAccessRulesProtected; grants=@($entries)} | ConvertTo-Json -Compress -Depth 4
"""


def inspect_permissions(path: Path, *, directory: bool = False) -> None:
    """Inspect a disposable runner file without changing its security descriptor."""
    require_runner()
    assert not path.is_symlink() and not path.is_junction()
    assert path.is_dir() if directory else path.is_file()
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    # Windows PowerShell parses embedded quotes in -Command a second time.
    encoded = base64.b64encode(_READ_ACL.encode("utf-16le")).decode("ascii")
    result = subprocess.run(
        [str(shell), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        env=dict(os.environ, DAILIES_DRILL_FILE=str(path)),
        stdout=subprocess.PIPE,
        check=True,
        timeout=10,
    )
    acl = json.loads(result.stdout)
    check_acl(directory, acl["protected"], acl["grants"])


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
            assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
            db.execute("CREATE TABLE synthetic (message TEXT)")
            db.execute("INSERT INTO synthetic VALUES (?)", (MARKER,))
            db.commit()
            for suffix in ("-wal", "-shm"):
                inspect_permissions(path.with_name(path.name + suffix))
            assert db.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",)
        if action in ("create", "backup"):
            inspect_permissions(path)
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
        root = Path(folder) / "private"
        root.mkdir(mode=0o700)
        inspect_permissions(root, directory=True)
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


if __name__ == "__main__":
    exercise()
    print("Verified private Windows directory and inherited database, WAL, SHM and backup permissions")
    print("Windows synthetic key checks passed across processes, replacement, removal and cleanup")
