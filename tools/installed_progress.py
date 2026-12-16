"""Rehearse protected folder delivery on one disposable macOS or Linux runner."""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable

import yaml

from dailies import vault
from dailies.storage import Store


def invoke(workspace: Path, *args: str) -> str:
    """Reopen the installed wheel and its selected workspace in a fresh process."""
    return subprocess.run(
        [sys.executable, "-I", "-m", "dailies", *args],
        env=dict(os.environ, DAILIES_DB=str(workspace), DAILIES_UPDATE_CHECK="0"),
        cwd=workspace.parent,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout


def exchange(root: Path, publisher: Path, receiver: Path, run: Callable[..., str]) -> None:
    """Compare the projection after each delivery with an independent expected prefix."""
    folder = root / "Manila 東京"
    folder.mkdir()
    signer = str(root / "publisher.key")
    reader = str(root / "reader.key")
    recipients = root / "recipients.yaml"
    grant = root / "grant.yaml"

    def read(workspace, *args):
        return json.loads(run(workspace, *args, "--json"))

    run(publisher, "plan", "APP-1", "Private sender title", "--project", "Portal")
    run(receiver, "plan", "APP-1", "Receiver owns this", "--project", "Local")

    def local_history():
        issue = read(receiver, "show", "APP-1")
        assert (issue["project"], issue["title"], issue["tasks"]) == ("Local", "Receiver owns this", [])
        with closing(Store(receiver, read_only=True).db) as db:
            return db.execute("SELECT seq,feature,event FROM events ORDER BY seq").fetchall()

    original = local_history()
    assert len(original) == 1
    run(publisher, "policy", "keygen", signer)
    public = read(receiver, "team-keygen", reader)["public_key"]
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
    receive = [*authority, "--recipient-key", reader]
    checked = read(receiver, "team-grant", "check", *receive, "--expect", prepared["digest"])
    assert checked["status"] == "matched"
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
    previous = None
    for number, cursor, status in [(3, 0, "gap"), (1, 1, "gap"), (2, 3, "current"), (2, 3, "current")]:
        result = read(receiver, "team-receive", *receive, "--file", str(files[number - 1]))
        assert (result["status"], result["cursor"], result["observations"]) == (status, cursor, cursor)
        assert local_history() == original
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
    other = root / "divergent"
    other.mkdir()
    run(branch, "add", "APP-1", "Different task")
    alternate = read(branch, "team-send", *authority, *keys, "--folder", str(other), "--issue", "APP-1")
    for path in (alternate["file"], str(files[-1])):
        conflict = read(receiver, "team-receive", *receive, "--file", path)
        assert (conflict["status"], conflict["cursor"], conflict["dispute"]) == ("conflict", 1, 2)
        assert read(receiver, "team-progress", *receive)["counts"]["done"] == 0
        held = read(receiver, "team-compare", "receiver", *receive)
        assert held["status"] == "conflict" and "code" not in held
        assert local_history() == original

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
        assert local_history() == original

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


def main() -> None:
    if (
        not __debug__
        or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"
        or os.getenv("GITHUB_ACTIONS") != "true"
    ):
        raise SystemExit("Requires assertions and a disposable GitHub-hosted runner.")
    with TemporaryDirectory() as directory:
        root = Path(directory)
        receiver = root / "reader.vault"
        invoke(receiver, "vault-create", str(receiver))
        (file,) = receiver.glob("*.cipher")
        try:
            exchange(root, root / "publisher.db", receiver, invoke)
        finally:
            vault.backend().delete_password(vault.SERVICE, file.stem)
    print("Suspended receiver held both replay and new work from the disconnected copy.")
    print("Protected delivery 3, 1, 2, 2 converged after restarts. Old send and replay refused.")


if __name__ == "__main__":
    main()
