"""Rehearse publisher retirement across stale restore and signed rollback on an installed wheel."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from dailies.team import SOURCE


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


def publisher(root: Path, label: str, recipients: Path | None) -> dict:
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
        *(("--recipients", recipients) if recipients else ()),
    )
    return dict(
        key=public, source=result["source"], report=Path(result["file"]).read_text(encoding="utf-8")
    )


def prepare(root: Path, recipients: Path | None) -> dict:
    """Only public keys, signed policy packages and synthetic reports leave the signer."""
    issuer = root / "issuer.db"
    signer = root / "policy.key"
    return dict(
        authority=command(issuer, "policy", "keygen", signer)["public_key"],
        policies=[
            sign(issuer, signer, number, revision, source).read_text(encoding="utf-8")
            for number, revision, source in ((41, "7", "human"), (42, "8", "ci"), (43, "7", "human"))
        ],
        original=publisher(root, "original", recipients),
        replacement=publisher(root, "replacement-sender", recipients),
    )


def report_args(root: Path, label: str, report: dict, recipient: Path | None) -> tuple:
    folder = root / label
    folder.mkdir()
    source = report["source"]
    if not SOURCE.fullmatch(source):
        raise ValueError("Invalid synthetic report source")
    (folder / f"dailies-{source}-1.json").write_bytes(report["report"].encode("utf-8"))
    trust = root / f"{label}.yaml"
    record = dict(owner="Riley", projects=["Portal"], minimum_revision=1, public_key=report["key"])
    trust.write_text(
        json.dumps(dict(version=1, exchange="portal", publishers={source: record})), encoding="utf-8"
    )
    return (
        "team-checkpoint",
        "--team-folder",
        folder,
        "--team-trust",
        trust,
        *(("--recipient-key", recipient) if recipient else ()),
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


NOTE = "Synthetic note withdrawn after backup"
SUMMARY = ("milestones", "show", "Portal", "--release", "pilot")


def prepare_work(invoke, key: str, folder: Path) -> None:
    """Set up real work before backing up. Use only the installed CLI."""
    invoke("add", key, "Build")
    invoke("add", key, "Review")
    invoke("done", key, "1")
    invoke("start", key, "2")
    plan = folder / "work.yaml"
    milestone = dict(id="pilot", name="Pilot", goal="Ready for review", tasks={key: [1, 2]})
    plan.write_text(json.dumps(dict(version=1, project="Portal", milestones=[milestone])), encoding="utf-8")
    invoke("milestones", "draft", "Portal", "--from", str(plan))
    invoke("milestones", "apply", "Portal", "--draft", "v1")
    # Windows does not provide the POSIX mode bits required for private receipts.
    if os.name != "nt":
        invoke("note", key, NOTE, "--task", "2")
        assert NOTE in json.dumps(invoke("timeline", key))


def withdraw_after_backup(invoke, key: str) -> dict:
    if os.name != "nt":
        [entry] = invoke("withdraw", key)
        invoke("withdraw", key, "--note", entry["note"])
    checkpoint = invoke("withdrawal-checkpoint")
    assert checkpoint["receipts"] == int(os.name != "nt")
    return checkpoint


def verify_work(invoke, key: str, checkpoint: dict) -> None:
    assert invoke("withdrawal-checkpoint") == checkpoint
    if checkpoint["receipts"]:
        [entry] = invoke("withdraw", key)
        assert entry["withdrawn"]
        history = json.dumps(invoke("timeline", key))
        assert NOTE not in history and "[Note withdrawn]" in history
    result = invoke("milestones", "show", "Portal", "--milestone", "pilot")
    assert result["approved"] == "v1"
    group = result["milestone"]
    assert [(t["feature"], t["task"], t["status"]) for t in group["tasks"]] == [
        (key, 1, "done"),
        (key, 2, "active"),
    ]
    assert invoke(*SUMMARY)["roadmap"]["percent"] == 50


def exercise(root: Path, data: dict, recipient: Path | None) -> None:
    receiver = root / "receiver.db"
    command(receiver, "plan", "WEB-1", "Confirm policy", "--project", "Portal")

    def before(*args):
        return command(receiver, *args)

    prepare_work(before, "WEB-1", root)
    packages = [root / f"package-{i}.json" for i in (41, 42, 43)]
    for package, content in zip(packages, data["policies"], strict=True):
        package.write_bytes(content.encode("utf-8"))
    initial, second, rollback = packages
    apply = ("policy", "apply", "Portal")
    first = command(receiver, *apply, initial, "--trust", data["authority"], "--checkpoint", 41)
    assert command(receiver, *apply, second)["digest"] != first["digest"]
    old_key = data["original"]["key"]
    old = report_args(root, "previous", data["original"], recipient)
    check_accepted(receiver, old, data["original"]["source"])
    backup = root / "before.db"
    command(receiver, "backup", backup)
    original = backup.read_bytes()
    withdrawal = withdraw_after_backup(before, "WEB-1")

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
    command(
        restored,
        *restore,
        "--retirement-records",
        records,
        "--withdrawal-checkpoint",
        "0" * 64,
        reject="Withdrawal checkpoint mismatch",
    )
    assert not restored.exists()
    restore += ("--withdrawal-checkpoint", withdrawal["checkpoint"])
    if withdrawal["receipts"]:
        # The CLI derives its private receipt store from the test database's parent.
        isolated = root / "without-receipts" / "replacement.db"
        isolated.parent.mkdir()
        command(
            isolated, *restore, "--retirement-records", records, reject="Withdrawal checkpoint mismatch"
        )
        assert not isolated.exists()
    command(restored, *restore, reject="retirement checkpoint mismatch")
    assert not restored.exists()
    command(restored, *restore, "--retirement-records", records)
    assert backup.read_bytes() == original

    def after(*args):
        return command(restored, *args)

    verify_work(after, "WEB-1", withdrawal)
    output = root / "progress.html"
    command(restored, *SUMMARY, "--html", output, reject="Publication paused")
    assert not output.exists()
    status = command(restored, "sharing", "status")
    assert status["pending_projects"] == ["Portal"] and status["publication"] == "paused"
    resume = ("sharing", "resume", status["pauses"][0]["id"])
    command(restored, *resume, reject="--checkpoint")

    # A rollback must have the earlier content under a fresh signed rollout.
    command(restored, *apply, second, "--checkpoint", 43, reject="trusted checkpoint")
    command(restored, *resume, reject="--checkpoint")
    applied = command(restored, *apply, rollback, "--checkpoint", 43)
    assert applied["rollout"] == 43 and applied["digest"] == first["digest"]
    assert command(restored, *resume)["publication"] == "available"
    assert command(restored, *retire)["retired"]
    check_retired(restored, old)
    replacement = data["replacement"]
    assert replacement["key"] != old_key
    new = report_args(root, "new", replacement, recipient)
    check_accepted(restored, new, replacement["source"])
    check_retired(restored, old)
    verify_work(after, "WEB-1", withdrawal)
    after(*SUMMARY, "--html", output)
    body = output.read_text(encoding="utf-8")
    assert "50%" in body and NOTE not in body and "WEB-1" not in body
    assert backup.read_bytes() == original
    print(f"Recovered approved work · withdrawals {withdrawal['receipts']} · retirements 1")
    assert not receiver.exists()
    assert command(restored, "retirement-checkpoint")["checkpoint"] == saved["checkpoint"]


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run this check with assertions enabled.")
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--publish", type=Path, help="write a fresh synthetic signed public fixture")
    modes.add_argument("--receive", type=Path, help="exercise the receiver using a public fixture")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        if args.publish:
            data = prepare(root, None)
            with args.publish.open("x", encoding="utf-8") as output:
                json.dump(data, output)
            print("Prepared public signed recovery fixture")
            sys.exit(0)
        if args.receive:
            exercise(root, json.loads(args.receive.read_text(encoding="utf-8")), None)
        else:
            recipient = root / "recipient.key"
            public = command(root / "setup.db", "team-keygen", recipient)["public_key"]
            recipients = root / "recipients.yaml"
            recipients.write_text(json.dumps([public]), encoding="utf-8")
            exercise(root, prepare(root, recipients), recipient)
    print("Retirement survived stale restore, signed rollback and publisher replacement")
