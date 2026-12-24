"""Exercise the installed distribution outside the checkout in a disposable workspace."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def exercise(root):
    if not __debug__:
        raise RuntimeError("Run this check with assertions enabled.")
    title = "Résumé · Manila 東京"
    database = root / "Local data" / "día.db"
    env = dict(
        # Use the encodings that a person's own computer has.
        {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("DAILIES_") and k not in ("PYTHONUTF8", "PYTHONIOENCODING")
        },
        HOME=str(root),
        USERPROFILE=str(root),
        DAILIES_USER="Riley",
    )

    def run(*args, failure=False, db=database):
        process = subprocess.run(
            ["dailies", *args],
            env=dict(env, DAILIES_DB=str(db)),
            cwd=root,
            capture_output=True,
            encoding="utf-8",
            timeout=30,
        )
        if (process.returncode != 0) != failure or "Traceback" in process.stderr:
            raise RuntimeError(f"{args[0]} returned {process.returncode}: {process.stderr}")
        if failure:
            assert not process.stdout
        return process.stderr if failure else process.stdout

    def read(*args, db=database):
        return json.loads(run(*args, "--json", db=db))

    if sys.platform == "win32":
        for command, message in (
            (["policy", "keygen"], "POSIX"),
            (["team-keygen"], "POSIX"),
            (["team-notice-keygen"], "POSIX"),
            (["vault-create"], "macOS or Linux"),
        ):
            target = root / "unused.vault"
            assert message in run(*command, str(target), failure=True)
            assert not target.exists() and not database.exists()
        print("Windows refused unsupported setup before writing keys, vaults or the workspace")

    run("plan", "WIN-1", title, "--project", "Portal")
    assert database.is_file()
    task = str(read("add", "WIN-1", "Verify delivery")["id"])
    run("start", "WIN-1", task)
    run("pause", "WIN-1", task)
    run("start", "WIN-1", task)
    # Assistants and scripts read this output through a pipe.
    for command in (["show", "WIN-1"], ["list"], ["now"]):
        assert title in run(*command), command
    run("inbox")  # Its default time zone needs time zone data, which Windows does not have.
    # A snapshot must recover the earlier state, even after more work is recorded.
    backup = root / "Before completion 東京.db"
    recovered = root / "Restored copy día.db"
    history = read("timeline", "WIN-1")
    active = read("show", "WIN-1")
    assert active["tasks"][0]["status"] == "active"
    expected = ["plan", "add", "start", "pause", "start"]
    assert [event["kind"] for event in history["events"]] == expected
    assert read("backup", str(backup))["result"] == "backed up"
    snapshot = backup.read_bytes()
    run("done", "WIN-1", task)
    issue = read("show", "WIN-1")
    assert issue["title"] == title and issue["tasks"][0]["status"] == "done"
    assert title in run("watch", "WIN-1")
    assert "Unknown feature" in run("show", "MISSING", failure=True)
    assert read("milestones", "show", "Portal")["unassigned"]["done"] == 1
    assert "Profile ready" in run("milestones", "watch", "--demo")
    assert read("show", "WIN-1")["event_count"] == issue["event_count"]

    finished_history = read("timeline", "WIN-1")
    assert [event["kind"] for event in finished_history["events"]] == [*expected, "done"]
    for operation in ("backup", "restore"):
        assert "unused destination" in run(operation, str(backup), failure=True)
    empty = root / "empty.db"
    empty.touch()
    assert "supported Dailies database" in run("restore", str(empty), db=recovered, failure=True)
    assert not recovered.exists()
    assert read("restore", str(backup), db=recovered)["result"] == "restored"
    restored = read("show", "WIN-1", db=recovered)
    assert restored["title"] == title and restored["tasks"][0]["status"] == "active"
    assert restored["event_count"] == active["event_count"]
    assert read("timeline", "WIN-1", db=recovered) == history
    assert read("sharing", "status", db=recovered)["publication"] == "paused"
    assert read("sharing", "status")["publication"] == "available"
    assert read("show", "WIN-1")["tasks"][0]["status"] == "done"
    assert read("timeline", "WIN-1") == finished_history
    assert backup.read_bytes() == snapshot
    print("Installed backup, overwrite refusal and recovery passed")

    assert run("init", "claude")
    assert "ready" in run("update", "--skills")
    note = read("note", "WIN-1", "Sent by mistake")["note"]
    run("withdraw", "WIN-1", "--note", note)
    assert "Sent by mistake" not in run("timeline", "WIN-1")
    # On Windows npm is a command file, which only starts by its full path.
    if shutil.which("npm"):
        run("time", "WIN-1", "tool-version", "--", "npm", "--version")
    print("Installed note withdrawal and timed command passed")

    # Real Git runs the installed hook, which must find the installed command.
    checkout = root / "Local data" / "portal checkout"

    def git(*args):
        settings = ("user.name=Riley", "user.email=riley@example.com", "commit.gpgsign=false")
        options = [part for setting in settings for part in ("-c", setting)]
        subprocess.run(
            ["git", *options, *args],
            env=dict(env, DAILIES_DB=str(database)),
            cwd=checkout,
            check=True,
            timeout=30,
        )

    checkout.mkdir()
    git("init", "-q")
    git("remote", "add", "origin", "https://github.com/example/portal")
    run("project", "repo", "Portal", "--add", "--path", str(checkout))
    root, workspace = checkout, root  # Run the next commands inside the checkout.
    assert read("git-hook", "--install")["result"] == "installed"
    subjects = []
    for args in (("-m", "WIN-1: first try"), ("--amend", "-m", f"WIN-1: {title}")):
        started = time.perf_counter()
        git("commit", "-q", "--allow-empty", *args)
        subjects.append(args[-1])
        print(f"Commit with the hook took {time.perf_counter() - started:.2f}s")
        deadline = time.monotonic() + 30
        while [row["subject"] for row in read("show", "WIN-1")["commits"]] != subjects[-1:]:
            assert time.monotonic() < deadline, "The hook did not record the commit"
            time.sleep(0.2)
    assert read("git-hook", "--remove")["result"] == "removed"
    root = workspace
    print("Installed Git hook recorded a commit and its replacement")

    if sys.platform == "win32":
        assert "require macOS or Linux" in run("web", "status", failure=True)
        from dailies.seen import locked_folder

        with locked_folder(root):
            # A separate process must be unable to acquire the same byte.
            subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    """import msvcrt
with open('.lock', 'r+b') as file:
    try:
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError as exc:
        if exc.errno != 13:
            raise
    else:
        raise AssertionError('Competing lock succeeded')
""",
                ],
                cwd=root,
                check=True,
                timeout=15,
            )
        with locked_folder(root):
            pass
    print("Installed CLI workflow passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="Dailies test ") as folder:
        exercise(Path(folder))
