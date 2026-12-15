"""Verify cross-process OS key custody on disposable GitHub-hosted runners only."""

import os
import subprocess
import sys
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dailies import protected_copy, recovery, vault


def interrupted_restore(archive, target, after):
    publish = protected_copy.publish

    def interrupt(staged, final):
        if after:
            publish(staged, final)
        os._exit(78)

    with patch.object(protected_copy, "publish", interrupt):
        recovery.snapshot(archive, target, restore=True)


def interruption_drill(backup, run):
    (archive,) = backup.glob("*.snapshot")
    original = archive.read_bytes()
    for after in (False, True):
        target = backup.parent / f"cutover-{after}.vault"
        process = get_context("spawn").Process(target=interrupted_restore, args=(backup, target, after))
        process.start()
        process.join(30)
        if process.is_alive():
            process.kill()
            process.join()
        assert process.exitcode == 78
        (file,) = target.iterdir()
        try:
            if after:
                assert file.suffix == ".cipher" and file.stat().st_nlink == 1
                assert "Synthetic activity" in run("list", "--json", workspace=target)
            else:
                assert file.suffix == ".staged"
                try:
                    run("list", workspace=target)
                except subprocess.CalledProcessError as error:
                    assert "Protected workspace locked" in error.stderr
                else:
                    raise AssertionError("Opened incomplete restore")
            assert archive.read_bytes() == original
        finally:
            vault.backend().delete_password(vault.SERVICE, file.stem)
    print("Interrupted before and after atomic restore publication. Archive unchanged.")


def exercise():
    if os.getenv("RUNNER_ENVIRONMENT") != "github-hosted" or os.getenv("GITHUB_ACTIONS") != "true":
        raise SystemExit("This test requires an ephemeral GitHub-hosted runner.")
    with TemporaryDirectory() as folder:
        root = Path(folder) / "test.vault"

        backup = Path(folder) / "daily.backup.vault"
        target = Path(folder) / "restored.vault"

        def run(*args, workspace=root):
            return subprocess.run(
                [sys.executable, "-m", "dailies", *args],
                env=dict(os.environ, DAILIES_DB=str(workspace)),
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            ).stdout

        run("vault-create", str(root))
        (file,) = root.glob("*.cipher")
        try:
            run("plan", "TEST-1", "Synthetic activity")
            assert "Synthetic activity" in run("list", "--json")
            run("backup", str(backup))
        finally:
            vault.backend().delete_password(vault.SERVICE, file.stem)
        try:
            run("list")
        except subprocess.CalledProcessError as error:
            assert "Protected workspace locked" in error.stderr
        else:
            raise AssertionError("Unexpected access after synthetic key removal.")
        (archive,) = backup.glob("*.snapshot")
        try:
            interruption_drill(backup, run)
            run("restore", str(backup), workspace=target)
        finally:
            vault.backend().delete_password(vault.SERVICE + ".backup", archive.stem)
        (restored,) = target.glob("*.cipher")
        try:
            assert "Synthetic activity" in run("list", "--json", workspace=target)
        finally:
            vault.backend().delete_password(vault.SERVICE, restored.stem)
        print("Native service creation, reopen, locked state and independent backup recovery passed.")
        source = Path(folder) / "legacy.db"
        snapshot = Path(folder) / "offline.db"
        converted = Path(folder) / "converted.backup.vault"
        reopened = Path(folder) / "converted.vault"
        run("plan", "OLD-1", "Offline example", workspace=source)
        run("backup", str(snapshot), workspace=source)
        before = snapshot.read_bytes()
        run("vault-import", str(snapshot), str(converted), workspace=source)
        (file,) = converted.glob("*.snapshot")
        try:
            run("restore", str(converted), workspace=reopened)
        finally:
            vault.backend().delete_password(vault.SERVICE + ".backup", file.stem)
        (file,) = reopened.glob("*.cipher")
        try:
            assert "Offline example" in run("list", "--json", workspace=reopened)
            assert snapshot.read_bytes() == before
        finally:
            vault.backend().delete_password(vault.SERVICE, file.stem)
        print("Offline snapshot conversion and fresh process recovery passed.")


if __name__ == "__main__":
    exercise()
