"""Exercise the installed launcher and reporting workflow without a model or network."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from dailies.assistants import PROVIDERS

# Local processes stand in for the interactive tools. No user configuration is loaded.
REPORTER = """#!/bin/sh
set -eu
test "$DAILIES_FEATURE" = APP-42
test "$DAILIES_PROJECT" = Portal
test "$DAILIES_USER" = Riley
test -n "$DAILIES_SESSION"
test -n "$DAILIES_AGENT"
test -s "$EXPECTED_SKILL"
dailies show APP-42 --json
dailies add APP-42 'Draft invitation'
dailies start APP-42 1
dailies note APP-42 'Check the invitation link' --task 1
dailies pause APP-42 1
dailies add APP-42 'Verify whitespace' --test
dailies start APP-42 2
dailies time APP-42 unit-tests --task 2 -- python -c "assert ' Jo '.strip() == 'Jo'"
dailies show APP-42 --json | python -c 'import json,sys; assert json.load(sys.stdin)["done"] == 0'
dailies result APP-42 2 pass 'Whitespace verified'
"""


def check_launcher(name, provider, folder):
    folder.mkdir()
    executable = folder / provider.command[0]
    executable.write_text(REPORTER, encoding="utf-8")
    executable.chmod(0o700)
    env = {
        "PATH": str(folder) + os.pathsep + os.environ["PATH"],
        "HOME": str(folder),
        "DAILIES_DB": str(folder / "tracker.db"),
        "DAILIES_USER": "Riley",
        "EXPECTED_SKILL": str(folder / provider.skill),
    }

    def run(*args):
        result = subprocess.run(
            ["dailies", *args], env=env, cwd=folder, text=True, capture_output=True, timeout=30
        )
        if result.returncode != 0:
            raise RuntimeError(f"{name} {args} failed\n{result.stdout}\n{result.stderr}")
        return result.stdout

    run("init", name)
    check = json.loads(run("init", name, "--check", "--json"))["assistants"][0]
    assert check["status"] == "ready" and Path(check["executable"]).samefile(executable)
    assert json.loads(run("info", "--json"))["schema"] is None
    run("plan", "APP-42", "Invite a user", "--project", "Portal")
    run("run", "APP-42", name)
    report = json.loads(run("activity", "APP-42", "--json"))
    assert (report["done"], report["total"]) == (1, 2)
    assert not report["working"] and not report["delivery"]["finished"]
    step = report["flows"][0]["steps"][0]
    assert step["name"] == "unit-tests" and step["status"] == "ok" and step["seconds"] >= 0
    events = [json.loads(line) for line in run("events", "--feature", "APP-42").splitlines()]
    sessions = [event["data"]["action"] for event in events if event["kind"] == "session"]
    assert sessions == ["start", "end"]
    assert all(e["user"] == "Riley" and e["agent"] == provider.name for e in events[1:])
    assert not any(e["kind"] in ("stage", "review") for e in events)
    print(f"Passed installed {name} launcher with local stand-in")


def check_assistants():
    with tempfile.TemporaryDirectory() as root:
        for name, provider in PROVIDERS.items():
            check_launcher(name, provider, Path(root) / name)


if __name__ == "__main__":
    check_assistants()
