"""Rehearse publisher retirement across stale restore and signed rollback on an installed wheel."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def command(db: Path, *args, reject: str = "") -> dict:
    """Each invocation reopens one disposable workspace without inherited Dailies settings."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("DAILIES_")}
    env.update(
        HOME=str(db.parent),
        USERPROFILE=str(db.parent),
        DAILIES_USER="Sam",
        DAILIES_DB=str(db),
        DAILIES_UPDATE_CHECK="0",
        PYTHONUTF8="1",
    )
    run = subprocess.run(
        [sys.executable, "-I", "-m", "dailies", *map(str, args), "--json"],
        cwd=db.parent,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    if reject:
        assert run.returncode and reject in run.stderr and "Traceback" not in run.stderr, run.stderr
        return {}
    if run.returncode:
        raise RuntimeError(f"{args[0]} failed: {run.stderr}")
    return json.loads(run.stdout)


def sign(db: Path, signer: Path, rollout: int, revision: str, source: str) -> Path:
    profile = dict(
        revision=revision,
        stages=["build", "review", "release"],
        review={"stage": "review", "checks": {"tests": {"source": source, "weight": 10}}},
    )
    config = db.parent / f"rules-{rollout}.yaml"
    config.write_text(json.dumps(dict(version=1, teams={"web": profile})), encoding="utf-8")
    package = db.parent / f"policy-{rollout}.json"
    command(
        db,
        "policy",
        "sign",
        "Portal",
        "--team",
        "web",
        "--config",
        config,
        "--rollout",
        rollout,
        "--reason",
        "Recovery rehearsal",
        "--expires",
        "2099-01-01",
        "--signing-key",
        signer,
        "--output",
        package,
    )
    return package


def publisher(root: Path, label: str, recipients: Path) -> tuple[str, str, tuple]:
    db = root / f"{label}.db"
    signer = root / f"{label}.key"
    public = command(db, "policy", "keygen", signer)["public_key"]
    command(db, "plan", "INV-8", "Check delivery", "--project", "Portal")
    folder = root / label
    folder.mkdir()
    result = command(
        db,
        "share",
        "--project",
        "Portal",
        "--as",
        "Riley",
        "--folder",
        folder,
        "--exchange",
        "portal",
        "--signing-key",
        signer,
        "--recipients",
        recipients,
    )
    trust = root / f"{label}.yaml"
    record = dict(owner="Riley", projects=["Portal"], minimum_revision=1, public_key=public)
    trust.write_text(
        json.dumps(dict(version=1, exchange="portal", publishers={result["source"]: record})),
        encoding="utf-8",
    )
    return (
        public,
        result["source"],
        (
            "team-checkpoint",
            "--team-folder",
            folder,
            "--team-trust",
            trust,
            "--recipient-key",
            root / "recipient.key",
        ),
    )


def check_accepted(receiver: Path, report: tuple, source: str) -> None:
    result = command(receiver, *report)
    assert result["observed"] == 1 and not result["warnings"]
    assert set(result["recorded"]) == {source}
    revision, digest = result["recorded"][source]
    assert revision == 1 and digest


def check_retired(receiver: Path, old: tuple) -> None:
    result = command(receiver, *old)
    assert result["observed"] == 0 and result["recorded"] == {}
    assert any("retired publisher" in warning for warning in result["warnings"])


def exercise(root: Path) -> None:
    receiver = root / "receiver.db"
    command(receiver, "plan", "WEB-1", "Confirm policy", "--project", "Portal")
    signer = root / "policy.key"
    authority = command(receiver, "policy", "keygen", signer)["public_key"]
    apply = ("policy", "apply", "Portal")
    first = command(
        receiver, *apply, sign(receiver, signer, 41, "7", "human"), "--trust", authority, "--checkpoint", 41
    )
    second = sign(receiver, signer, 42, "8", "ci")
    assert command(receiver, *apply, second)["digest"] != first["digest"]

    public = command(receiver, "team-keygen", root / "recipient.key")["public_key"]
    recipients = root / "recipients.yaml"
    recipients.write_text(json.dumps([public]), encoding="utf-8")
    old_key, old_source, old = publisher(root, "original", recipients)
    check_accepted(receiver, old, old_source)
    backup = root / "before.db"
    command(receiver, "backup", backup)
    original = backup.read_bytes()

    retire = ("team-retire", "--exchange", "portal", "--public-key", old_key)
    preview = command(receiver, *retire)
    assert command(receiver, *retire, "--confirm", preview["confirmation"])["changed"]
    records = root / "decisions.json"
    saved = command(receiver, "retirement-checkpoint", "--save", records)
    assert saved["retirements"] == 1
    # The old receiver must play no role in verification or policy issuance.
    receiver.rename(root / "offline.db")
    restored = root / "replacement.db"
    restore = ("restore", backup, "--retirement-checkpoint", saved["checkpoint"])
    command(restored, *restore, reject="retirement checkpoint mismatch")
    assert not restored.exists()
    command(restored, *restore, "--retirement-records", records)
    assert backup.read_bytes() == original
    status = command(restored, "sharing", "status")
    assert status["pending_projects"] == ["Portal"] and status["publication"] == "paused"
    resume = ("sharing", "resume", status["pauses"][0]["id"])
    command(restored, *resume, reject="--checkpoint")

    # A rollback must have the earlier content under a fresh signed rollout.
    rollback = sign(restored, signer, 43, "7", "human")
    command(restored, *apply, second, "--checkpoint", 43, reject="trusted checkpoint")
    command(restored, *resume, reject="--checkpoint")
    applied = command(restored, *apply, rollback, "--checkpoint", 43)
    assert applied["rollout"] == 43 and applied["digest"] == first["digest"]
    assert command(restored, *resume)["publication"] == "available"
    assert command(restored, *retire)["retired"]
    check_retired(restored, old)
    new_key, new_source, new = publisher(root, "replacement-sender", recipients)
    assert new_key != old_key
    check_accepted(restored, new, new_source)
    check_retired(restored, old)
    assert not receiver.exists()
    assert command(restored, "retirement-checkpoint")["checkpoint"] == saved["checkpoint"]


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run this check with assertions enabled.")
    with tempfile.TemporaryDirectory() as folder:
        exercise(Path(folder))
    print("Retirement survived stale restore, signed rollback and publisher replacement")
