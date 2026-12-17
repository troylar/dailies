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
    after = history(database)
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
        files = {
            path: path.read_bytes()
            for directory in (".agents", ".codex", ".kiro", ".claude", ".config", ".copilot")
            for path in (home / directory).rglob("*")
            if path.is_file()
        }
        if first is not None:
            assert files == first
        first = files
    assert history(database) == after
    print(f"0.5.0 to {version} passed with {len(before)} prior events and five assistant configurations")


if __name__ == "__main__":
    baseline, wheel, target = sys.argv[1:]
    with tempfile.TemporaryDirectory() as folder:
        exercise(Path(folder).resolve(), Path(baseline).resolve(), Path(wheel).resolve(), target)
