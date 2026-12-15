"""Exercise the installed distribution outside the checkout in a disposable workspace."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def exercise(root):
    title = "Résumé · Manila 東京"
    database = root / "Local data" / "día.db"
    env = dict(
        {k: v for k, v in os.environ.items() if not k.startswith("DAILIES_")},
        HOME=str(root),
        USERPROFILE=str(root),
        DAILIES_DB=str(database),
        DAILIES_USER="Riley",
        PYTHONUTF8="1",
    )

    def run(*args, failure=False):
        process = subprocess.run(
            ["dailies", *args], env=env, cwd=root, capture_output=True, encoding="utf-8", timeout=30
        )
        if (process.returncode != 0) != failure or "Traceback" in process.stderr:
            raise RuntimeError(f"{args[0]} returned {process.returncode}: {process.stderr}")
        return process.stderr if failure else process.stdout

    def read(*args):
        return json.loads(run(*args, "--json"))

    run("plan", "WIN-1", title, "--project", "Portal")
    assert database.is_file()
    task = str(read("add", "WIN-1", "Verify delivery")["id"])
    run("start", "WIN-1", task)
    run("pause", "WIN-1", task)
    run("start", "WIN-1", task)
    run("done", "WIN-1", task)
    issue = read("show", "WIN-1")
    assert issue["title"] == title and issue["tasks"][0]["status"] == "done"
    assert title in run("watch", "WIN-1")
    assert "Unknown feature" in run("show", "MISSING", failure=True)
    assert read("milestones", "show", "Portal")["unassigned"]["done"] == 1
    assert "Profile ready" in run("milestones", "watch", "--demo")
    assert read("show", "WIN-1")["event_count"] == issue["event_count"]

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
