"""Verify cross-process OS key custody on disposable GitHub-hosted runners only."""

import json
import os
import subprocess
import sys
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dailies import protected_copy, recovery, team_batches, vault, vault_import
from dailies.storage import Store
from tools import installed_recovery as work


def interrupted_copy(source, target, after):
    publish = protected_copy.publish

    def interrupt(staged, final):
        if after:
            publish(staged, final)
        os._exit(78)

    with patch.object(protected_copy, "publish", interrupt):
        if vault.archive(target):
            vault_import.convert(source, target)
        else:
            recovery.snapshot(source, target, restore=True)


def interrupt_at_publication(source, target, after):
    process = get_context("spawn").Process(target=interrupted_copy, args=(source, target, after))
    process.start()
    process.join(30)
    if process.is_alive():
        process.kill()
        process.join()
    assert process.exitcode == 78
    (file,) = target.iterdir()
    assert file.stat().st_nlink == 1
    return file


def conversion_drill(snapshot, run):
    original = snapshot.read_bytes()
    for after in (False, True):
        archive = snapshot.parent / f"convert-{after}.backup.vault"
        workspace = snapshot.parent / f"reopen-{after}.vault"
        file = interrupt_at_publication(snapshot, archive, after)
        try:
            assert snapshot.read_bytes() == original
            if after:
                assert file.suffix == ".snapshot"
                run("restore", str(archive), workspace=workspace)
                (restored,) = workspace.glob("*.cipher")
                try:
                    assert "Offline example" in run("list", "--json", workspace=workspace)
                    with closing(Store(workspace, read_only=True).db) as db:
                        assert db.execute("SELECT * FROM progress_grants").fetchall() == [
                            ("pilot", 3, "fixture")
                        ]
                        assert db.execute("SELECT * FROM progress_outbox").fetchall() == [
                            ("pilot", 1, "fixture", b"sample")
                        ]
                finally:
                    vault.backend().delete_password(vault.SERVICE, restored.stem)
            else:
                assert file.suffix == ".staged"
                try:
                    run("restore", str(archive), workspace=workspace)
                except subprocess.CalledProcessError as error:
                    assert "Encrypted copy failed" in error.stderr
                    assert not workspace.exists()
                else:
                    raise AssertionError("Restored incomplete conversion")
        finally:
            vault.backend().delete_password(vault.SERVICE + ".backup", file.stem)
    print("Interrupted before and after conversion publication. Offline snapshot unchanged.")


def interruption_drill(backup, run):
    (archive,) = backup.glob("*.snapshot")
    original = archive.read_bytes()
    for after in (False, True):
        target = backup.parent / f"cutover-{after}.vault"
        file = interrupt_at_publication(backup, target, after)
        try:
            if after:
                assert file.suffix == ".cipher"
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


@dataclass(frozen=True)
class _Recovery:
    packages: dict[int, str]
    original: str
    publishers: list[tuple[str, ...]]
    records: str
    checkpoint: str
    withdrawal: dict
    grants: str
    backup_id: str


def _prepare_backup(backup, run) -> _Recovery:
    folder = backup.parent
    signer = folder / "policy.key"
    public = json.loads(run("policy", "keygen", str(signer), "--json"))["public_key"]
    expires = (datetime.now(UTC).date() + timedelta(days=30)).isoformat()
    packages = {}
    for number, config in ((41, "teams"), (42, "web-revision-2"), (43, "teams")):
        packages[number] = str(folder / f"policy-{number}.json")
        run(
            "policy",
            "sign",
            "Portal",
            "--config",
            f"examples/{config}.yaml",
            "--team",
            "web",
            "--rollout",
            str(number),
            "--expires",
            expires,
            "--reason",
            "Synthetic recovery",
            "--signing-key",
            str(signer),
            "--output",
            packages[number],
        )
    run("policy", "apply", "Portal", packages[41], "--trust", public, "--checkpoint", "41")
    run("plan", "TEST-1", "Synthetic activity", "--project", "Portal")
    assert "Synthetic activity" in run("list", "--json")

    def invoke(*args):
        return json.loads(run(*args, "--json"))

    work.prepare_work(invoke, "TEST-1", folder)
    policies = []
    publishers = []
    for index in (1, 2):
        policy = json.loads(run("policy", "status", "Portal", "--json"))
        policies.append(policy["digest"])
        key = json.loads(run("policy", "keygen", str(folder / f"sender-{index}.key"), "--json"))
        flags = ("team-retire", "--exchange", "portal", "--public-key", key["public_key"], "--json")
        publishers.append(flags)
        token = json.loads(run(*flags))["confirmation"]
        run(*flags, "--confirm", token)
        if index == 1:
            assert json.loads(run("retirement-checkpoint", "--json"))["retirements"] == 1
            backup_id = invoke("backup", str(backup))["backup_id"]
            withdrawal = work.withdraw_after_backup(invoke, "TEST-1")
            run("policy", "apply", "Portal", packages[42])
    assert policies[0] != policies[1]
    records = str(folder / "retirements")
    pin = json.loads(run("retirement-checkpoint", "--save", records, "--json"))
    assert pin["retirements"] == 2
    grants = invoke("grant-checkpoint")["checkpoint"]
    return _Recovery(
        packages, policies[0], publishers, records, pin["checkpoint"], withdrawal, grants, backup_id
    )


def _restore_backup(backup, target, run, scenario):
    args = (
        "restore",
        str(backup),
        "--backup-id",
        scenario.backup_id,
        "--retirement-checkpoint",
        scenario.checkpoint,
        "--withdrawal-checkpoint",
    )
    pin = scenario.withdrawal["checkpoint"]
    records = ("--retirement-records", scenario.records)
    _reject_restore(target.parent / "incomplete.vault", run, *args, pin)
    _reject_restore(target.parent / "mismatch.vault", run, *args, "0" * 64, *records)
    _reject_restore(
        target.parent / "wrong-grants.vault", run, *args, pin, *records, "--grant-checkpoint", "0" * 64
    )
    receipt = json.loads(
        run(*args, pin, *records, "--grant-checkpoint", scenario.grants, "--json", workspace=target)
    )
    assert receipt["backup_id"] == scenario.backup_id


def _reject_restore(rejected, run, *args):
    try:
        run(*args, workspace=rejected)
    except subprocess.CalledProcessError as error:
        assert "Encrypted copy failed" in error.stderr
        assert not list(rejected.glob("*.cipher"))
    else:
        raise AssertionError("Published a protected workspace without both checkpoints")
    finally:
        for staged in rejected.glob("*.staged"):
            vault.backend().delete_password(vault.SERVICE, staged.stem)


def _verify_recovery(target, run, scenario):

    def read(*args):
        return json.loads(run(*args, "--json", workspace=target))

    assert "Synthetic activity" in run("list", "--json", workspace=target)
    work.verify_work(read, "TEST-1", scenario.withdrawal)
    before = read("policy", "status", "Portal")
    assert before["hold"] and before["rollout"] == 41
    assert read("sharing", "status")["publication"] == "disabled"
    try:
        run("policy", "apply", "Portal", scenario.packages[41], "--checkpoint", "42", workspace=target)
    except subprocess.CalledProcessError as error:
        assert "does not match the trusted checkpoint" in error.stderr
    else:
        raise AssertionError("Accepted an obsolete policy against a newer checkpoint")
    assert read("policy", "status", "Portal") == before
    run("policy", "apply", "Portal", scenario.packages[43], "--checkpoint", "43", workspace=target)
    after = read("policy", "status", "Portal")
    assert after["rollout"] == 43 and after["digest"] == scenario.original and not after["hold"]
    assert read("sharing", "status")["publication"] == "disabled"
    work.verify_work(read, "TEST-1", scenario.withdrawal)
    output = target.parent / "blocked.html"
    try:
        read(*work.SUMMARY, "--html", str(output))
    except subprocess.CalledProcessError as error:
        assert "unavailable for protected workspaces" in error.stderr
        assert not output.exists()
    else:
        raise AssertionError("Published a protected roadmap")
    print("Protected recovery preserved active work, withdrawal and publication restrictions")
    assert read("grant-checkpoint")["checkpoint"] == scenario.grants
    assert read("retirement-checkpoint") == {"retirements": 2, "checkpoint": scenario.checkpoint}
    for flags in scenario.publishers:
        assert json.loads(run(*flags, workspace=target))["retired"]
    print(
        "Two publisher retirements survived recovery and signed rollback. Event publication remains disabled."
    )


def exercise():
    if os.getenv("RUNNER_ENVIRONMENT") != "github-hosted" or os.getenv("GITHUB_ACTIONS") != "true":
        raise SystemExit("This test requires an ephemeral GitHub-hosted runner.")
    with TemporaryDirectory() as folder:
        root = Path(folder) / "test.vault"

        backup = Path(folder) / "daily.backup.vault"
        target = Path(folder) / "restored.vault"

        def run(*args, workspace=root):
            return subprocess.run(
                [sys.executable, "-I", "-m", "dailies", *args],
                env=dict(os.environ, DAILIES_DB=str(workspace)),
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            ).stdout

        run("vault-create", str(root))
        (file,) = root.glob("*.cipher")
        try:
            scenario = _prepare_backup(backup, run)
        finally:
            vault.backend().delete_password(vault.SERVICE, file.stem)
        try:
            run("list")
        except subprocess.CalledProcessError as error:
            assert "Protected workspace locked" in error.stderr
        else:
            raise AssertionError("Unexpected access after synthetic key removal.")
        (archive,) = backup.glob("*.snapshot")
        inspect = ("storage-check", "--backup-id", scenario.backup_id, "--json")
        try:
            before = archive.read_bytes()
            report = json.loads(run(*inspect, workspace=backup))
            assert report["backup_id_matches"] is True and report["ready"] is False
            assert archive.read_bytes() == before and list(backup.iterdir()) == [archive]
            interruption_drill(backup, run)
            _restore_backup(backup, target, run, scenario)
        finally:
            vault.backend().delete_password(vault.SERVICE + ".backup", archive.stem)
        (restored,) = target.glob("*.cipher")
        try:
            try:
                run(*inspect, workspace=backup)
            except subprocess.CalledProcessError as error:
                assert "Protected backup check failed" in error.stderr and not error.stdout
            else:
                raise AssertionError("Unexpected verification after removing the synthetic backup key.")
            assert archive.read_bytes() == before
            print("Offline inspection passed with the backup key and refused after key removal.")
            _verify_recovery(target, run, scenario)
        finally:
            vault.backend().delete_password(vault.SERVICE, restored.stem)
        print("Native service creation, reopen, locked state and independent backup recovery passed.")
        source = Path(folder) / "legacy.db"
        snapshot = Path(folder) / "offline.db"
        converted = Path(folder) / "converted.backup.vault"
        reopened = Path(folder) / "converted.vault"
        run("plan", "OLD-1", "Offline example", workspace=source)
        with closing(Store(source).db) as db:
            with db:
                team_batches.publisher_tables(db)
                db.execute("INSERT INTO progress_grants VALUES ('pilot', 3, 'fixture')")
                db.execute("INSERT INTO progress_outbox VALUES ('pilot', 1, 'fixture', ?)", (b"sample",))
        run("backup", str(snapshot), workspace=source)
        conversion_drill(snapshot, run)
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
