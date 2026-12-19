"""Rehearse protected folder delivery on disposable macOS and Linux runners."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import ExitStack, closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable

import yaml

from dailies import rollouts, team, team_crypto, vault
from dailies.storage import Store

PLAN_FILES = ("plan-grant.yaml", "plan-expect.json", "plan-1.json", "plan-2.json")
VECTOR_FILES = (
    "grant.yaml",
    "reference.json",
    "batch-1.json",
    "batch-2.json",
    "batch-3.json",
    "batch-4.json",
)


def invoke(workspace: Path, *args: str, input_batch: bytes | None = None) -> str:
    """Reopen the installed wheel and its selected workspace in a fresh process."""
    return subprocess.run(
        [sys.executable, "-I", "-m", "dailies", *args],
        env=dict(os.environ, DAILIES_DB=str(workspace), DAILIES_UPDATE_CHECK="0"),
        cwd=workspace.parent,
        check=True,
        capture_output=True,
        text=True,
        input=None if input_batch is None else input_batch.decode("ascii"),
        timeout=45,
    ).stdout


def publish(root: Path, publisher: Path, public: str, run: Callable[..., str]) -> None:
    """Build a synthetic stream in a private scratch directory."""
    folder = root / "Manila 東京"
    folder.mkdir()
    signer = str(root / "publisher.key")
    recipients = root / "recipients.yaml"
    grant = root / "grant.yaml"

    def read(workspace, *args):
        return json.loads(run(workspace, *args, "--json"))

    run(publisher, "plan", "APP-1", "Private sender title", "--project", "Portal")
    run(publisher, "policy", "keygen", signer)
    recipients.write_text(json.dumps([public]), encoding="utf-8")
    expiry = (datetime.now(timezone.utc) + timedelta(days=2)).date().isoformat()
    keys = ["--signing-key", signer, "--recipients", str(recipients)]
    prepared = read(
        publisher,
        "team-grant",
        "prepare",
        "--project",
        "Portal",
        "--exchange",
        "pilot",
        *keys,
        "--expires",
        expiry,
        "--output",
        str(grant),
    )
    authority = ["--grant", str(grant)]
    send = ["team-send", *authority, *keys, "--folder", str(folder)]
    files = []
    branch = root / "divergent.db"
    for action in (("add", "Private task"), ("start", "1"), ("done", "1")):
        run(publisher, action[0], "APP-1", action[1])
        files.append(Path(read(publisher, *send, "--issue", "APP-1")["file"]))
        if len(files) == 1:
            # Preserve a second synthetic history with the same first position.
            with closing(sqlite3.connect(publisher)) as source, closing(sqlite3.connect(branch)) as copy:
                source.backup(copy)
    assert len(set(files)) == 3 and set(folder.iterdir()) == set(files)
    for file in files:
        body = file.read_bytes()
        assert b"Private" not in body and b"APP-1" not in body

    code = read(publisher, "team-compare", "publisher", *authority)["code"]
    other = root / "divergent"
    other.mkdir()
    run(branch, "add", "APP-1", "Different task")
    alternate = read(branch, "team-send", *authority, *keys, "--folder", str(other), "--issue", "APP-1")

    # The counts fixture contributes six public files.
    output = root / "vector"
    output.mkdir()
    (output / "grant.yaml").write_bytes(grant.read_bytes())
    for i, file in enumerate([*files, Path(alternate["file"])], 1):
        (output / f"batch-{i}.json").write_bytes(file.read_bytes())
    (output / "reference.json").write_text(
        json.dumps(dict(digest=prepared["digest"], code=code, platform=sys.platform)), encoding="utf-8"
    )


def publish_plan(root: Path, run: Callable[..., str], *, folder_only: bool = False) -> None:
    """Send two revisions with the synthetic publisher and the configured recipient."""
    publisher = root / "plan-publisher.db"
    out = root / "vector"
    grant = root / "plan-grant.yaml"
    folder = root / "plans"
    folder.mkdir()
    keys = ["--signing-key", str(root / "publisher.key"), "--recipients", str(root / "recipients.yaml")]

    def read(*args):
        return json.loads(run(publisher, *args, "--json"))

    run(publisher, "plan", "APP-1", "Issue a receipt", "--project", "Checkout")
    run(publisher, "add", "APP-1", "Receipt delivery")
    run(publisher, "add", "APP-1", "Build receipt", "--parent", "1")
    run(publisher, "add", "APP-1", "Verify payment", "--parent", "1", "--test")
    run(
        publisher,
        "depends",
        "APP-1",
        "--add",
        "dailies:payment",
        "--task",
        "3",
        "--condition",
        "Local condition",
    )
    prepared = read(
        "team-grant",
        "prepare",
        "--project",
        "Checkout",
        "--exchange",
        "pilot",
        *([] if folder_only else ["--allow-pipe"]),
        "--plan-issue",
        "APP-1",
        *keys,
        "--expires",
        (datetime.now(timezone.utc) + timedelta(days=2)).date().isoformat(),
        "--output",
        str(grant),
    )
    (out / "plan-grant.yaml").write_bytes(grant.read_bytes())
    authority = ["--grant", str(grant)]
    pins = []
    codes = []
    for number in (1, 2):
        if number == 2:
            run(publisher, "done", "APP-1", "2")
            run(publisher, "add", "APP-1", "Check printed copy")
        preview = read("team-plan", "preview", *authority)
        pins.append(preview["plan"]["pin"])
        reviewed = ["--plan", preview["confirm"]]
        replay = ["--replay", str(number)]
        send = ["team-send", *authority, *keys]
        if folder_only:
            try:
                run(publisher, *send, "--pipe", *reviewed)
            except subprocess.CalledProcessError as exc:
                assert not exc.stdout and "Folder-only grant" in exc.stderr
            else:
                raise AssertionError("Folder-only grant allowed a pipe transfer")
            sent = read(*send, "--folder", str(folder), *reviewed)
            body = Path(sent["file"]).read_bytes()
        elif number == 1:
            body = run(publisher, *send, "--pipe", *reviewed).encode("ascii")
            sent = read(*send, "--folder", str(folder), *replay)
        else:
            sent = read(*send, "--folder", str(folder), *reviewed)
            body = run(publisher, *send, "--pipe", *replay).encode("ascii")
        assert sent["position"] == number
        if not folder_only:
            assert body == Path(sent["file"]).read_bytes(), "Pipe and folder bytes differ"
        assert b"Verify payment" not in body and b"Local condition" not in body
        codes.append(read("team-compare", "publisher", *authority)["code"])
        (out / f"plan-{number}.json").write_bytes(body)
    assert pins[0] != pins[1]
    expected = dict(
        platform=sys.platform,
        digest=prepared["digest"],
        codes=codes,
        pin=pins[1],
        plan=team.digest(preview["plan"]),
    )
    (out / "plan-expect.json").write_text(json.dumps(expected), encoding="utf-8")


def verify_interrupted(
    root: Path, receiver: Path, vector: Path, run: Callable[..., str], platform: str
) -> None:
    """Read the other runner's plan on both routes without changing the local issue history."""
    expected = json.loads((vector / "plan-expect.json").read_bytes())
    assert expected["platform"] == platform
    grant = vector / "plan-grant.yaml"
    first, second = [(vector / f"plan-{n}.json").read_bytes() for n in (1, 2)]
    disabled = root / "withdrawn-pipe.yaml"
    disabled.write_text(
        json.dumps(dict(yaml.safe_load(grant.read_bytes()), enabled=False, epoch=2)), encoding="utf-8"
    )

    def history():
        with closing(Store(receiver, read_only=True).db) as db:
            return db.execute("SELECT seq,feature,event FROM events ORDER BY seq").fetchall()

    original = history()
    assert original

    def read(*args, data=None, authority=grant):
        result = run(
            receiver,
            *args,
            "--grant",
            str(authority),
            "--recipient-key",
            str(root / "reader.key"),
            "--json",
            input_batch=data,
        )
        assert history() == original
        return json.loads(result)

    def refuse(payload, reason):
        try:
            read("team-receive", "--pipe", data=payload)
        except subprocess.CalledProcessError as exc:
            assert exc.returncode == 1 and not exc.stdout and reason in exc.stderr
        else:
            raise AssertionError("Expected pipe refusal")
        assert history() == original

    checked = read("team-grant", "check", "--expect", expected["digest"])
    assert checked["status"] == "matched" and checked["allow_pipe"] is True
    folder = root / "mixed-route"
    folder.mkdir()
    (folder / "progress-2.json").write_bytes(second)
    gap = read("team-receive", "--folder", str(folder))
    assert (gap["status"], gap["cursor"], gap["missing"]) == ("gap", 0, 1)
    refuse(first[:-1], "Unreadable progress batch")
    partial = read("team-receive")
    assert (partial["status"], partial["cursor"], partial["observations"]) == ("gap", 0, 0)
    assert read("team-plan", "show") == dict(schema="dailies.team-plan.v1", status="gap")
    accepted = read("team-receive", "--pipe", data=first)
    assert (accepted["status"], accepted["cursor"], accepted["observations"]) == ("current", 2, 2)
    view = read("team-plan", "show")
    assert view["status"] == "received" and view["position"] == 2
    assert view["plan"]["pin"] == expected["pin"] and team.digest(view["plan"]) == expected["plan"], (
        "Mixed route plan differs from the reviewed preview"
    )
    (folder / "progress-1.json").write_bytes(first)
    replay = read("team-receive", "--folder", str(folder))
    assert (replay["verified"], replay["advanced"], replay["observations"]) == (2, 0, 2)
    assert read("team-plan", "show") == view
    assert read("team-receive", authority=disabled)["status"] == "suspended"
    refuse(second, "Stale or conflicting stream grant")
    assert read("team-plan", "show", authority=disabled) == dict(
        schema="dailies.team-plan.v1", status="suspended"
    )
    print(
        f"Mixed plan {platform} to {sys.platform} verified interruption, pipe retry, folder replay and withdrawal."
    )


def verify_plan(
    root: Path,
    receiver: Path,
    vector: Path,
    run: Callable[..., str],
    platform: str,
    check_history: Callable[[], None],
) -> None:
    """Reopen the other host's plan at each step. No publisher paths or private keys travel."""
    expected = json.loads((vector / "plan-expect.json").read_text(encoding="utf-8"))
    assert expected["platform"] == platform, "Wrong plan publisher platform"
    grant = root / "reviewed-plan.yaml"
    grant.write_bytes((vector / "plan-grant.yaml").read_bytes())
    keys = ["--grant", str(grant), "--recipient-key", str(root / "reader.key")]

    def read(*args):
        return json.loads(run(receiver, *args, *keys, "--json"))

    matched = read("team-grant", "check", "--expect", expected["digest"])
    assert matched["status"] == "matched" and matched["plan_issue"] == "APP-1"
    folder = root / "incoming-plans"
    folder.mkdir()
    for step, number in enumerate((2, 1, 1), 1):
        target = folder / f"progress-{step}.json"
        payload = (vector / f"plan-{number}.json").read_bytes()
        if step == 2:
            target.write_bytes(payload[:32])
            partial = read("team-receive", "--folder", str(folder))
            assert (partial["verified"], partial["skipped"], partial["advanced"]) == (1, 1, 0)
            assert read("team-plan", "show") == dict(schema="dailies.team-plan.v1", status="gap")
            check_history()
        target.write_bytes(payload)
        receipt = read("team-receive", "--folder", str(folder))
        assert (receipt["verified"], receipt["advanced"]) == (step, 2 if step == 2 else 0)
        view = read("team-plan", "show")
        check_history()
        if step == 1:
            assert view == dict(schema="dailies.team-plan.v1", status="gap")
            assert read("team-plan", "pickup") == dict(schema="dailies.team-plan-pickup.v1", status="gap")
            continue
        assert (view["status"], view["position"], view["epoch"]) == ("received", 2, 1)
        event, plan = view["event"], view["plan"]
        assert (event["project"], event["key"], event["done"], event["total"]) == (
            "Checkout",
            "APP-1",
            1,
            3,
        )
        assert plan["pin"] == expected["pin"] and team.digest(plan) == expected["plan"], (
            "Plan differs from publisher preview"
        )
        assert set(plan) == {"title", "pin", "tasks", "requirements"} and plan["title"] == "Issue a receipt"
        assert plan["requirements"] == [dict(ref="dailies:payment", tasks=[3])]
        assert plan["tasks"] == [
            dict(id=1, name="Receipt delivery", parent=0, test=False, status="group", milestone=None),
            dict(id=2, name="Build receipt", parent=1, test=False, status="done", milestone=None),
            dict(id=3, name="Verify payment", parent=1, test=True, status="todo", milestone=None),
            dict(id=4, name="Check printed copy", parent=0, test=False, status="todo", milestone=None),
        ]
        assert "Local condition" not in json.dumps(view)
        try:
            read("team-plan", "pickup", "--expect-stream", expected["codes"][0])
        except subprocess.CalledProcessError as exc:
            assert exc.returncode == 1 and not exc.stdout and "comparison failed (ahead)" in exc.stderr
        else:
            raise AssertionError("Accepted outdated publisher comparison")
        waited = read("team-receive", "--folder", str(folder), "--until", expected["codes"][1])
        assert waited["status"] == "matched" and waited["position"] == 2
        pickup = read(
            "team-plan", "pickup", "--expect-pin", expected["pin"], "--expect-stream", expected["codes"][1]
        )
        assert pickup["stream_checked"]
        assert pickup["pin_checked"] and pickup["position"] == 2 and pickup["remaining"] == 2
        assert pickup["items"] == plan["tasks"][2:] and pickup["groups"] == plan["tasks"][:1]
        assert pickup["requirements"] == plan["requirements"]
        assert "Build receipt" not in json.dumps(pickup)
        check_history()
    print("Verified publisher history at pickup and refused an outdated code.")
    print("Verified incomplete delivery, repair and duplicate replay.")
    verify_suspended_recovery(receiver, vector, folder, grant, keys, run)
    check_history()
    print(
        f"Plan {platform} to {sys.platform} verified gap, pin, scoped dependency, duplicate and withdrawal."
    )


def verify_suspended_recovery(receiver, vector, folder, grant, keys, run):
    """Restore only the post-suspension snapshot, then challenge it with the old delivery."""
    root = receiver.parent

    def read(workspace, *args):
        return json.loads(run(workspace, *args, "--json"))

    def history(workspace):
        with closing(Store(workspace, read_only=True).db) as db:
            return db.execute("SELECT * FROM events ORDER BY seq").fetchall()

    with ExitStack() as cleanup:

        def backup(name):
            path = root / f"{name}.backup.vault"
            identity = read(receiver, "backup", str(path))["backup_id"]
            cleanup.callback(vault.backend().delete_password, vault.SERVICE + ".backup", identity)
            return path, identity

        original = history(receiver)
        prior = read(receiver, "grant-checkpoint")
        old, old_id = backup("active-plan")
        disabled = dict(yaml.safe_load(grant.read_bytes()), enabled=False, epoch=2)
        grant.write_text(json.dumps(disabled), encoding="utf-8")
        assert read(receiver, "team-receive", "--folder", str(folder), *keys)["status"] == "suspended"
        assert read(receiver, "team-plan", "show", *keys) == dict(
            schema="dailies.team-plan.v1", status="suspended"
        )
        suspended = dict(schema="dailies.team-plan-pickup.v1", status="suspended")
        assert read(receiver, "team-plan", "pickup", *keys) == suspended
        latest = read(receiver, "grant-checkpoint")
        assert latest["receivers"] == prior["receivers"] and latest["checkpoint"] != prior["checkpoint"]
        current, current_id = backup("suspended-plan")
        # Establish that the same archive and ID pass with their original grant state.
        control = read(
            old, "storage-check", "--backup-id", old_id, "--grant-checkpoint", prior["checkpoint"]
        )
        assert control["grant_checkpoint_matches"] and not control["ready"]
        required = ["--grant-checkpoint", latest["checkpoint"]]
        try:
            run(old, "storage-check", "--backup-id", old_id, *required, "--json")
        except subprocess.CalledProcessError as exc:
            assert not exc.stdout and "independent grant checkpoint" in exc.stderr
        else:
            raise AssertionError("Accepted a backup predating suspension")
        checks = ["--backup-id", current_id, *required]
        report = read(current, "storage-check", *checks)
        assert report["grant_checkpoint_matches"] and report["backup_id_matches"] and not report["ready"]
        stale = root / "stale-plan.vault"
        try:
            run(stale, "restore", str(old), "--backup-id", old_id, *required, "--json")
        except subprocess.CalledProcessError as exc:
            assert not exc.stdout and "Encrypted copy failed" in exc.stderr
        else:
            raise AssertionError("Restored a backup predating suspension")
        assert not list(stale.glob("*.cipher"))
        restored = root / "recovered-plan.vault"
        receipt = read(restored, "restore", str(current), *checks)
        (file,) = restored.glob("*.cipher")
        cleanup.callback(vault.backend().delete_password, vault.SERVICE, file.stem)
        assert receipt["backup_id"] == current_id
        assert read(restored, "team-plan", "pickup", *keys) == suspended
        try:
            run(
                restored,
                "team-receive",
                "--grant",
                str(vector / "plan-grant.yaml"),
                "--recipient-key",
                str(root / "reader.key"),
                "--folder",
                str(folder),
                "--json",
            )
        except subprocess.CalledProcessError as exc:
            assert not exc.stdout and "Stale or conflicting stream grant" in exc.stderr
        else:
            raise AssertionError("Restored receiver accepted the older plan grant")
        assert read(restored, "grant-checkpoint") == latest
        assert read(restored, "team-plan", "pickup", *keys) == suspended
        assert history(restored) == original
        print("Suspended plan stayed unavailable after restore and stale replay.")


def verify(
    root: Path, receiver: Path, vector: Path, run: Callable[..., str], platform: str, *, plans: bool = False
) -> Callable[[], None]:
    """Compare the projection after each delivery with an independent expected prefix."""
    assert {p.name for p in vector.iterdir()} == set(VECTOR_FILES + (PLAN_FILES if plans else ())), (
        "Unexpected vector contents"
    )
    prepared = json.loads((vector / "reference.json").read_text(encoding="utf-8"))
    assert prepared["platform"] == platform
    code = prepared["code"]
    grant = root / "receiver.yaml"
    grant.write_bytes((vector / "grant.yaml").read_bytes())
    files = [vector / f"batch-{i}.json" for i in range(1, 4)]
    reader = str(root / "reader.key")

    def read(workspace, *args):
        return json.loads(run(workspace, *args, "--json"))

    run(receiver, "plan", "APP-1", "Receiver owns this", "--project", "Local")

    def local_history():
        issue = read(receiver, "show", "APP-1")
        assert (issue["project"], issue["title"], issue["tasks"]) == ("Local", "Receiver owns this", [])
        with closing(Store(receiver, read_only=True).db) as db:
            return db.execute("SELECT seq,feature,event FROM events ORDER BY seq").fetchall()

    original = local_history()
    assert len(original) == 1

    def check_history():
        assert local_history() == original

    authority = ["--grant", str(grant)]
    receive = [*authority, "--recipient-key", reader]
    checked = read(receiver, "team-grant", "check", *receive, "--expect", prepared["digest"])
    assert checked["status"] == "matched"
    previous = None
    for number, cursor, status in [(3, 0, "gap"), (1, 1, "gap"), (2, 3, "current"), (2, 3, "current")]:
        result = read(receiver, "team-receive", *receive, "--file", str(files[number - 1]))
        assert (result["status"], result["cursor"], result["observations"]) == (status, cursor, cursor)
        check_history()
        progress = read(receiver, "team-progress", *receive)
        assert (progress["status"], progress["cursor"]) == (status, cursor)
        assert [(i["key"], i["done"], i["total"]) for i in progress["items"]] == (
            [("APP-1", int(cursor == 3), 1)] if cursor else []
        )
        comparison = read(receiver, "team-compare", "receiver", *receive, "--expect", code)
        if status == "gap":
            assert comparison["status"] == "gap" and "code" not in comparison
        else:
            assert comparison["status"] == "matched" and comparison["matched_through"] == 3
            if previous is not None:
                assert progress == previous
            previous = progress

    for path in (str(vector / "batch-4.json"), str(files[-1])):
        conflict = read(receiver, "team-receive", *receive, "--file", path)
        assert (conflict["status"], conflict["cursor"], conflict["dispute"]) == ("conflict", 1, 2)
        assert read(receiver, "team-progress", *receive)["counts"]["done"] == 0
        held = read(receiver, "team-compare", "receiver", *receive)
        assert held["status"] == "conflict" and "code" not in held
        check_history()

    return check_history


def verify_pipe(root: Path, publisher: Path, receiver: Path) -> None:
    """Pipe an installed publisher directly into a receiving CLI, then replay via folder."""
    grant = str(root / "pipe.yaml")
    keys = ["--signing-key", str(root / "publisher.key"), "--recipients", str(root / "recipients.yaml")]
    expiry = (datetime.now(timezone.utc) + timedelta(days=2)).date().isoformat()
    invoke(
        publisher,
        "team-grant",
        "prepare",
        "--allow-pipe",
        "--project",
        "Portal",
        "--exchange",
        "pipe",
        *keys,
        "--expires",
        expiry,
        "--output",
        grant,
    )
    send = ["team-send", "--grant", grant, *keys]
    accept = ["team-receive", "--grant", grant, "--recipient-key", str(root / "reader.key"), "--json"]
    cmd = [sys.executable, "-I", "-m", "dailies"]
    with subprocess.Popen(
        [*cmd, *send, "--issue", "APP-1", "--pipe"],
        stdout=subprocess.PIPE,
        cwd=root,
        env=dict(os.environ, DAILIES_DB=str(publisher), DAILIES_UPDATE_CHECK="0"),
    ) as source:
        try:
            result = subprocess.run(
                [*cmd, *accept, "--pipe"],
                stdin=source.stdout,
                cwd=root,
                env=dict(os.environ, DAILIES_DB=str(receiver), DAILIES_UPDATE_CHECK="0"),
                check=True,
                capture_output=True,
                timeout=45,
            )
            assert source.wait(timeout=10) == 0
        finally:
            if source.poll() is None:
                source.kill()
    first = json.loads(result.stdout)
    assert first["cursor"] == first["observations"] == 1
    folder = root / "pipe-replay"
    folder.mkdir()
    invoke(publisher, *send, "--replay", "1", "--folder", str(folder))
    again = json.loads(invoke(receiver, *accept, "--folder", str(folder)))
    assert again["advanced"] == 0 and again["recent"] == first["recent"] and again["observations"] == 1
    print("Pipe to protected vault and folder replay verified one logical observation.")


def exchange(root: Path, publisher: Path, receiver: Path, run: Callable[..., str]) -> None:
    """Use fresh private keys for the single-host suspension rehearsal."""
    reader = str(root / "reader.key")

    def read(workspace, *args):
        return json.loads(run(workspace, *args, "--json"))

    public = read(receiver, "team-keygen", reader)["public_key"]

    publish(root, publisher, public, run)
    check_history = verify(root, receiver, root / "vector", run, sys.platform)
    grant = root / "grant.yaml"
    branch = root / "divergent.db"
    folder = root / "Manila 東京"
    signer = str(root / "publisher.key")
    recipients = root / "recipients.yaml"
    keys = ["--signing-key", signer, "--recipients", str(recipients)]
    authority = ["--grant", str(grant)]
    receive = [*authority, "--recipient-key", reader]
    send = ["team-send", *authority, *keys, "--folder", str(folder)]

    disabled = root / "disabled.yaml"
    updated = dict(yaml.safe_load(grant.read_bytes()), enabled=False, epoch=2)
    disabled.write_text(json.dumps(updated), encoding="utf-8")
    # The disconnected copy still has the original grant. Only the receiver has
    # learned about the suspension. A queued replay and fresh work both arrive.
    revoked = ["--grant", str(disabled), "--recipient-key", reader]
    assert read(receiver, "team-receive", *revoked)["status"] == "suspended"
    returned = root / "returning"
    returned.mkdir()
    run(branch, "add", "APP-1", "Work completed offline")
    for selection in (("--replay", "1"), ("--issue", "APP-1")):
        delivery = read(branch, "team-send", *authority, *keys, "--folder", str(returned), *selection)
        incoming = ["--file", delivery["file"]]
        assert read(receiver, "team-receive", *revoked, *incoming)["status"] == "suspended"
        try:
            run(receiver, "team-receive", *receive, *incoming)
        except subprocess.CalledProcessError as exc:
            assert "Stale or conflicting stream grant" in exc.stderr
        else:
            raise AssertionError("Receiver accepted an earlier membership epoch")
        with closing(Store(receiver, read_only=True).db) as db:
            assert db.execute("SELECT epoch,cursor FROM progress_streams").fetchall() == [(2, 0)]
            assert db.execute("SELECT count(*) FROM progress_events").fetchone() == (0,)
        check_history()

    suspend = ["team-suspend", "--previous", str(grant), "--grant", str(disabled)]
    confirmation = read(publisher, *suspend)["confirmation"]
    run(publisher, *suspend, "--confirm", confirmation)
    before = {f: f.read_bytes() for f in folder.iterdir()}
    for selection in (("--issue", "APP-1"), ("--replay", "2")):
        try:
            run(publisher, *send, *selection)
        except subprocess.CalledProcessError as exc:
            assert "Stale or conflicting publisher grant" in exc.stderr
        else:
            raise AssertionError("Old publisher grant remained usable")
    assert before == {f: f.read_bytes() for f in folder.iterdir()}


def _dashboard_plan(root: Path, receiver: Path, run: Callable[..., str]) -> None:
    """Pin a single issue, then add two more to the project after saving both layouts."""
    run(receiver, "plan", "WEB-1", "Checkout", "--project", "Local")
    layout = root / "launch.yaml"
    for base, scope in enumerate(({"issues": ["WEB-1"]}, {"projects": ["Local"]})):
        doc = dict(version=1, title="Launch", scope=scope, order="priority", widgets=["progress", "issues"])
        layout.write_text(yaml.safe_dump(doc), encoding="utf-8")
        run(receiver, "views", "launch", "--save", str(layout), "--base", str(base))
    run(receiver, "views", "launch", "--pin", "1", "--base", "2")
    run(receiver, "plan", "WEB-2", "Support", "--project", "Local")
    run(receiver, "plan", "WEB-3", "Launch", "--project", "Local")
    for key, target, condition in (
        ("WEB-1", "demo/api#42", "Confirm contract"),
        ("WEB-2", "demo/api#42", "Confirm retry"),
        ("WEB-3", "local:WEB-2", "Review support"),
    ):
        run(receiver, "depends", key, "--add", target, "--condition", condition)


def verify_dashboard(root: Path, receiver: Path, vector: Path, run: Callable[..., str]) -> None:
    """Read the same public stream in a second vault with a saved dependency watchlist."""
    grant = root / "dashboard.yaml"
    grant.write_bytes((vector / "grant.yaml").read_bytes())
    stream = yaml.safe_load(grant.read_bytes())["stream"]
    receive = ["--grant", str(grant), "--recipient-key", str(root / "reader.key")]
    overview = ["team-dependency", "overview", "--dashboard", "launch", "--impact"]

    def read(*args):
        return json.loads(run(receiver, *args, *receive, "--json"))

    def history():
        with closing(Store(receiver, read_only=True).db) as db:
            return db.execute("SELECT seq,feature,event FROM events ORDER BY seq").fetchall()

    _dashboard_plan(root, receiver, run)
    original = history()
    digest = json.loads((vector / "reference.json").read_bytes())["digest"]
    assert read("team-grant", "check", "--expect", digest)["status"] == "matched"
    previous = None
    for number, expected in (
        (1, "current"),
        (3, "gap"),
        (2, "current"),
        (2, "current"),
        (4, "conflict"),
        (3, "conflict"),
    ):
        incoming = read("team-receive", "--file", str(vector / f"batch-{number}.json"))
        assert incoming["status"] == expected
        if number == 1:
            for key in ("WEB-1", "WEB-2"):
                saved = read("team-dependency", "save", key, "demo/api#42", stream, "APP-1")
                assert saved["association"] == "saved"
        project = read(*overview, "--revision", "2")
        pinned = read(*overview)
        terminal = run(receiver, *overview, "--revision", "2", *receive)
        assert history() == original
        if expected != "current":
            assert terminal.strip() == f"{expected.capitalize()} · Review batch 2 · Progress withheld"
            assert pinned == project == dict(schema="dailies.team-overview.v1", status=expected, batch=2)
            continue
        done = int(number == 2)
        assert "Dashboard launch · Revision 2" in terminal
        assert f"Fresh reports · {done}/1 tasks complete · {1 - done} left" in terminal
        assert "Delivery unknown" in terminal
        assert "Confirm contract" in terminal and "Confirm retry" in terminal
        for revision, view in enumerate((pinned, project), 1):
            assert view["dashboard"] == dict(id="launch", revision=revision)
            assert view["status"] == "current"
            selected = ["WEB-1"] if revision == 1 else ["WEB-1", "WEB-2", "WEB-3"]
            assert view["selected"] == selected
            assert view["counts"] == dict(
                selected=len(selected),
                requirements=len(selected),
                upstream=1,
                fresh=1,
                done=done,
                total=1,
                left=1 - done,
            )
            assert view["impact"]["ranking"][0] == dict(
                group=1, status="reported", direct=selected[:2], affected=selected
            )
        if number == 2:
            if previous is not None:
                assert (project, pinned) == previous
            previous = (project, pinned)
    print("Pinned and project dashboards counted one upstream task and withheld disputed progress.")


def public_vector(root: Path) -> str:
    """Public example bytes for codec interoperability ONLY. Anyone can decrypt."""
    raw = hashlib.shake_256(b"dailies public CI example v1").digest(team_crypto.KEY_BYTES)
    rollouts.private_file(root / "reader.key", lambda file: file.write_bytes(raw))
    _, mlkem, x25519, _, _ = team_crypto.primitives()
    ml = mlkem.MLKEM768PrivateKey.from_seed_bytes(raw[:64])
    x = x25519.X25519PrivateKey.from_private_bytes(raw[64:])
    return team_crypto.pack(team_crypto.public_bytes(ml, x))


def main() -> None:
    if (
        not __debug__
        or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"
        or os.getenv("GITHUB_ACTIONS") != "true"
    ):
        raise SystemExit("Requires assertions and a disposable GitHub-hosted runner.")
    with TemporaryDirectory() as directory:
        root = Path(directory)

        artifact = Path(os.environ["RUNNER_TEMP"]) / "progress-vector"
        if sys.argv[1:] == ["publish"]:
            publish(root, root / "publisher.db", public_vector(root), invoke)
            publish_plan(root, invoke)
            artifact.mkdir()
            for name in VECTOR_FILES + PLAN_FILES:
                (artifact / name).write_bytes((root / "vector" / name).read_bytes())
            return
        assert sys.argv[1:] in ([], ["receive"])
        receiver = root / "reader.vault"
        invoke(receiver, "vault-create", str(receiver))
        (file,) = receiver.glob("*.cipher")
        try:
            if sys.argv[1:]:
                source = {"darwin": "linux", "linux": "darwin"}[sys.platform]
                public_vector(root)
                history = verify(root, receiver, artifact, invoke, source, plans=True)
                verify_plan(root, receiver, artifact, invoke, source, history)
                dashboard = root / "launch.vault"
                invoke(dashboard, "vault-create", str(dashboard))
                (dashboard_file,) = dashboard.glob("*.cipher")
                try:
                    verify_dashboard(root, dashboard, artifact, invoke)
                    verify_interrupted(root, dashboard, artifact, invoke, source)
                finally:
                    vault.backend().delete_password(vault.SERVICE, dashboard_file.stem)
                print(
                    f"Public encrypted vector {source} to {sys.platform} passed replay and conflict checks."
                )
                return
            exchange(root, root / "publisher.db", receiver, invoke)
            verify_pipe(root, root / "publisher.db", receiver)
        finally:
            vault.backend().delete_password(vault.SERVICE, file.stem)
    print("Suspended receiver held both replay and new work from the disconnected copy.")
    print("Protected delivery 3, 1, 2, 2 converged after restarts. Old send and replay refused.")


if __name__ == "__main__":
    main()
