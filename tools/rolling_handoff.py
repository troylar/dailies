"""Exercise two generations of folder clients with disposable keys and stores."""

import os
import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

BASE = "7b0bae4c2479cfc6e865ed6e2c9c32b550e4f4b4"
ROOT = Path(__file__).resolve().parents[1]


def baseline(path):
    """Require the original receiver fixture and package, including a clean import path."""

    def git(*args):
        return subprocess.check_output(["git", "-C", path, *args], text=True).strip()

    if git("rev-parse", "HEAD") != BASE or git("status", "--porcelain", "--ignored"):
        raise SystemExit("Expected a clean, disposable dev58 pilot checkout at " + BASE)


def sender_command(old):
    # Never import both Dailies versions in the same interpreter.
    python = [sys.executable, "-I", "-B"]
    if old is None:
        return [*python, "-m", "dailies"]
    return [
        *python,
        "-c",
        "import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module('dailies',run_name='__main__')",
        str(old),
    ]


def exercise(old, receiving_old):
    if receiving_old:
        sys.path.insert(0, str(old))
    import dailies

    source = Path(dailies.__file__).resolve()
    if receiving_old:
        assert source == old / "dailies/__init__.py" and dailies.__version__ == "0.5.1.dev58"
    else:
        assert not source.is_relative_to(ROOT) and not source.is_relative_to(old)
        sys.path.insert(0, str(ROOT))
    from tests import test_folder_pilot as pilot

    assert Path(pilot.__file__).resolve() == (old if receiving_old else ROOT) / "tests/test_folder_pilot.py"
    original = pilot.invoke
    command = sender_command(None if receiving_old else old)
    calls = Counter()

    def invoke(workspace, *args):
        root = Path.cwd()
        assert workspace.resolve().is_relative_to(root)
        publisher = root / "sender"
        if not workspace.resolve().is_relative_to(publisher):
            output = original(workspace, *args)
            if args[0] == "team-receive" and "--until" in args:
                calls["wait"] += 1
            if args[:2] == ("team-plan", "pickup") and "--expect-pin" in args and "--expect-stream" in args:
                calls["pickup"] += 1
            return output

        # Only ordinary synthetic publisher stores cross the subprocess boundary.
        # The replacement case upgrades that store before the first inventory.
        assert workspace.suffix == ".db"
        if not receiving_old and args[:2] == ("team-grant", "inventory"):
            assert calls["publisher.db"] > 0
            calls["upgraded"] += 1
        if calls["upgraded"]:
            output = original(workspace, *args)
            calls["after", args[0]] += 1
            return output

        env = dict(
            HOME=str(publisher),
            USERPROFILE=str(publisher),
            DAILIES_DB=str(workspace),
            DAILIES_USER="Sam",
            DAILIES_UPDATE_CHECK="0",
            PATH=os.defpath,
        )
        result = subprocess.run(
            [*command, *args],
            cwd=publisher,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=True,
            text=True,
            timeout=30,
        )
        if args[0] == "team-send":
            calls[workspace.name] += 1
        return result.stdout

    cases = ["test_handoff_and_replacement"]
    if not receiving_old:
        cases.append("test_resume_on_replacement_recipient")
    suite = unittest.TestSuite(pilot.FolderPilot(name) for name in cases)
    with patch.object(pilot, "invoke", invoke):
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    assert result.testsRun == len(cases) and result.wasSuccessful()
    assert not result.skipped and not result.expectedFailures
    assert calls["sender.db"] and calls["pickup"]
    if receiving_old:
        assert not calls["wait"]
        print("Verified candidate to dev58 pinned pickup and restore")
    else:
        assert calls["wait"] and calls["after", "team-suspend"] and calls["after", "team-send"]
        print("Verified dev58 to candidate exact wait and upgraded publisher recovery")


if __name__ == "__main__":
    if not sys.flags.isolated or not sys.dont_write_bytecode or not __debug__:
        raise SystemExit("Use python -I -B with assertions enabled.")
    path = Path(sys.argv[1]).resolve()
    baseline(path)
    if len(sys.argv) == 2:
        # Check the installed wheel against this checkout first, then use the
        # same interpreter for both directions with different import roots.
        subprocess.run([sys.executable, "-I", "-B", ROOT / "tools/installed_pilot.py"], check=True)
        exercise(path, False)
        subprocess.run([sys.executable, "-I", "-B", __file__, path, "old-receiver"], check=True)
    elif sys.argv[2:] == ["old-receiver"]:
        exercise(path, True)
    else:
        raise SystemExit("Expected a baseline checkout.")
