"""Rehearse a public wheel upgrade in a temporary macOS or Linux profile."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import venv
from contextlib import closing
from pathlib import Path

PUBLIC_SHA256 = "8b13cb883c2eb5b55405cacd86464dbc409753107a862f68fe0f5404447b453b"


def history(path: Path) -> list[tuple]:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        return connection.execute("SELECT seq, feature, event FROM events ORDER BY seq").fetchall()


def assistant_files(home: Path) -> dict:
    return {
        path.relative_to(home): path.read_bytes()
        for directory in (".agents", ".codex", ".kiro", ".claude", ".config", ".copilot")
        for path in (home / directory).rglob("*")
        if path.is_file()
    }


def exercise(root: Path, public: Path, candidate: Path, version: str) -> None:
    if not __debug__:
        raise RuntimeError("Run with assertions enabled.")
    if hashlib.sha256(public.read_bytes()).hexdigest() != PUBLIC_SHA256:
        raise ValueError("Unexpected public 0.5.0 wheel digest")
    home = root / "Temporary user"
    home.mkdir()
    database = home / "work.db"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DAILIES_", "XDG_", "PYTHON"))}
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        DAILIES_DB=str(database),
        DAILIES_USER="Riley",
        DAILIES_UPDATE_CHECK="0",
    )
    venv.create(root / "env", with_pip=True)
    binaries = root / "env" / "bin"
    env["PATH"] = os.pathsep.join((str(binaries), env["PATH"]))

    def cli(*args):
        return subprocess.check_output(
            [binaries / "dailies", *args], cwd=home, env=env, text=True, timeout=30
        ).strip()

    def install(wheel, expected):
        subprocess.run(
            [
                binaries / "python",
                "-I",
                "-m",
                "pip",
                "--isolated",
                "install",
                "--only-binary=:all:",
                "--disable-pip-version-check",
                wheel,
            ],
            cwd=home,
            env=env,
            check=True,
            timeout=120,
        )
        assert cli("--version") == f"Dailies {expected}"

    install(public, "0.5.0")
    cli("init", "--all")
    cli("integrate", "--user", "--install")
    original_files = assistant_files(home)
    assert original_files
    for issue in ("NY-1", "MNL-2"):
        cli("plan", issue, "Shift handoff", "--project", "Portal")
        cli("add", issue, "Prepare")
        cli("add", issue, "Verify")
        cli("done", issue, "1")
    cli("start", "NY-1", "2")
    cli("backup", "original.db")
    before = history(database)
    assert before and history(home / "original.db") == before

    install(candidate, version)
    assert json.loads(cli("show", "NY-1", "--json"))["tasks"][1]["status"] == "active"
    assert history(database) == before
    cli("pause", "NY-1", "2")
    assert json.loads(cli("show", "NY-1", "--json"))["tasks"][1]["status"] == "todo"
    cli("add", "MNL-2", "Approval")
    cli("add", "MNL-2", "Check receipt", "--parent", "3", "--test")
    cli("wait", "MNL-2", "4", "Review receipt", "--on", "Taylor")
    pending = json.loads(cli("show", "MNL-2", "--json"))["tasks"][-1]
    assert (pending["id"], pending["parent"], pending["test"], pending["status"]) == (4, 3, True, "waiting")
    assert pending["waits"][-1]["on"] == "Taylor"
    newer = home / "candidate.db"
    cli("backup", str(newer))
    after = history(database)
    assert history(newer) == after
    assert after[: len(before)] == before and len(after) > len(before)
    assert history(home / "original.db") == before

    first = None
    for _ in range(2):
        cli("update", "--skills")
        cli("integrate", "--user", "--install")
        skills = json.loads(cli("init", "--all", "--check", "--json"))["assistants"]
        assert {row["id"] for row in skills} == {"claude", "codex", "opencode", "kiro", "copilot"}
        assert all(row["status"] == "ready" and row["installed"] == version for row in skills)
        cli("integrate", "--user", "--check")
        files = assistant_files(home)
        if first is not None:
            assert files == first
        first = files
    assert history(database) == after
    # Reinstall the baseline with its own profile. Never open the newer store
    # with the older CLI, even for the occupied-destination check.
    candidate_home = home
    backup = candidate_home / "original.db"
    home = root / "Rollback user"
    home.mkdir()
    restored = home / "recovered.db"
    env.update(HOME=str(home), USERPROFILE=str(home), DAILIES_DB=str(restored))
    for relative, contents in original_files.items():
        target = home / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(contents)
    install(public, "0.5.0")
    cli("integrate", "--user", "--check")
    assert assistant_files(home) == original_files

    cli("restore", str(backup))
    assert history(restored) == before
    assert json.loads(cli("show", "NY-1", "--json"))["tasks"][1]["status"] == "active"
    cli("done", "NY-1", "2")
    assert json.loads(cli("show", "NY-1", "--json"))["tasks"][1]["status"] == "done"
    edited = history(restored)
    assert edited[: len(before)] == before and len(edited) > len(before) and edited != after

    refused = subprocess.run(
        [binaries / "dailies", "restore", str(backup)],
        cwd=home,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert refused.returncode != 0 and "Choose an unused destination" in refused.stderr
    assert history(restored) == edited
    retry = home / "retry.db"
    env["DAILIES_DB"] = str(retry)
    cli("restore", str(backup))
    assert json.loads(cli("show", "NY-1", "--json"))["tasks"][1]["status"] == "active"
    assert history(retry) == history(backup) == before
    assert history(restored) == edited and history(database) == after
    assert assistant_files(candidate_home) == first

    # Return to the matching wheel before opening the post-upgrade backup.
    # Preserve the separate work completed under the older CLI.
    resumed = candidate_home / "resumed.db"
    home = candidate_home
    env.update(HOME=str(home), USERPROFILE=str(home), DAILIES_DB=str(resumed))
    install(candidate, version)
    cli("integrate", "--user", "--check")
    cli("restore", str(newer))
    assert history(resumed) == after
    assert json.loads(cli("show", "NY-1", "--json"))["tasks"][1]["status"] == "todo"

    def receipt_task():
        return json.loads(cli("show", "MNL-2", "--json"))["tasks"][-1]

    task = receipt_task()
    assert task["task_id"] == pending["task_id"]
    assert (task["parent"], task["test"], task["status"]) == (3, True, "waiting")
    wait = task["waits"][-1]
    assert (wait["on"], wait["reason"], wait["start"], wait["end"]) == (
        "Taylor",
        "Review receipt",
        pending["waits"][-1]["start"],
        None,
    )
    cli("start", "MNL-2", "4")
    active = receipt_task()
    assert active["status"] == "active" and active["waits"][-1]["end"] is not None
    continued = history(resumed)
    assert continued[: len(after)] == after and len(continued) > len(after)
    assert history(backup) == history(retry) == before and history(restored) == edited
    assert history(database) == history(newer) == after
    assert assistant_files(candidate_home) == first
    print("Recovered post-upgrade work and resumed the nested test without changing rollback edits.")
    print(
        f"0.5.0 to {version} and rollback passed with {len(before)} prior events and five assistant configurations"
    )


if __name__ == "__main__":
    baseline, wheel, target = sys.argv[1:]
    with tempfile.TemporaryDirectory() as folder:
        exercise(Path(folder).resolve(), Path(baseline).resolve(), Path(wheel).resolve(), target)
