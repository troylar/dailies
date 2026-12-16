"""Terminate a disposable publisher at each side of atomic snapshot replacement."""

import multiprocessing
import os
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from dailies import team
from dailies.storage import Store

NOW = 1780000000


def publish(store, folder):
    return team.publish(store, folder, ["Portal"], "Riley")


def interrupt(database, folder, after):
    store = Store(database, clock=lambda: NOW)
    replace = os.replace

    def stop(source, target):
        assert target.parent == folder and target.name.startswith("dailies-")
        if after:
            replace(source, target)
        os._exit(72 if after else 71)

    with patch.object(team.os, "replace", stop):
        publish(store, folder)


def visible(folder):
    reports, warnings = team.Folder(folder).read(NOW)
    assert not warnings, warnings
    (report,) = reports
    (issue,) = report["issues"]
    return report["revision"], issue["total"]


def exercise(root, after):
    database = root / "publisher.db"
    folder = root / "Team"
    folder.mkdir()
    store = Store(database, clock=lambda: NOW)
    with closing(store.db):
        store.write("A", "plan", "Riley", project="Portal", title="Resume publication")
        store.write("A", "add", "Riley", name="First")
        publish(store, folder)
        store.write("A", "add", "Riley", name="Second")
    child = multiprocessing.get_context("spawn").Process(target=interrupt, args=(database, folder, after))
    child.start()
    child.join(30)
    if child.is_alive():
        child.kill()
        child.join()
        raise TimeoutError("Publisher did not reach file replacement")
    assert child.exitcode == (72 if after else 71), child.exitcode
    assert visible(folder) == ((2, 2) if after else (1, 1))
    previous = max(folder.glob("dailies-*.json"), key=lambda p: team.read_file(p)["revision"])
    original = previous.read_bytes()
    restarted = Store(database, clock=lambda: NOW)
    with closing(restarted.db):
        restarted.write("A", "add", "Riley", name="After restart")
        result = publish(restarted, folder)
    assert result["revision"] > 2
    assert visible(folder) == (result["revision"], 3)
    assert previous.read_bytes() == original


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run this check with assertions enabled.")
    for after in (True, False):
        with tempfile.TemporaryDirectory() as directory:
            exercise(Path(directory), after)
        print("Recovered after publisher exit", "after" if after else "before", "replacement")
