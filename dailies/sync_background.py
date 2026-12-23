"""Keep team sync running without an open terminal.

A small file beside the database says that background sync is wanted. One process per database does the
work and holds a lock for as long as it lives, so a crash or a restarted computer leaves nothing stale.
Commands that use the database start the process again when it is wanted but not running.
"""

import json
import os
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Thread

from . import __version__
from .publishing import write_snapshot
from .sync_format import count, new_id
from .sync_receive import root
from .tracker import Error, require

MIN_INTERVAL = 10  # Seconds.
START_WAIT = 15  # Seconds until a new process must hold the lock.
STOP_WAIT = 30  # Seconds for a sync that is already running to finish.
SETTLE = 30  # Seconds before commands try again to start a process, so many at once start only one.
STEP = 1  # Seconds between two looks at the file, so that stopping is quick.
# Use the same installation even when called from another checkout.
BOOTSTRAP = (
    "import sys;sys.path.insert(0,sys.argv[1]);"
    "from dailies.sync_background import worker;worker(sys.argv[2],sys.argv[3])"
)


def marker(database: str) -> Path:
    return root(database) / "background.json"


def wanted(database: str) -> dict | None:
    """Return the saved choice. An unreadable file counts as off."""
    try:
        state = json.loads(marker(database).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    valid = (
        isinstance(state, dict)
        and count(state.get("interval"))
        and state["interval"] >= MIN_INTERVAL
        and isinstance(state.get("version"), str)
        and isinstance(state.get("token"), str)
    )
    return state if valid else None


@contextmanager
def lease(database: str, wait: float) -> Iterator[bool]:
    """Hold the lock if it is free. SQLite gives the same lock on every system and frees it after a crash."""
    path = root(database) / "background.lock"
    with closing(sqlite3.connect(path, timeout=wait, isolation_level=None)) as db:
        try:
            db.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            yield False
        else:
            yield True


def running(database: str) -> bool:
    if not (root(database) / "background.lock").exists():
        return False
    with lease(database, 0) as free:
        return not free


def worker(database: str, token: str) -> None:
    """Sync until the choice changes, or another process takes over with a newer one."""
    from . import sync

    def chosen() -> dict | None:
        state = wanted(database)
        return state if state and state["token"] == token and Path(database).exists() else None

    with lease(database, STOP_WAIT) as held:
        while held and (state := chosen()):
            try:
                sync.run(database)
            except (Error, OSError, sqlite3.Error):
                # A sync that fails is tried again. dailies sync status shows the last one that worked.
                pass
            due = time.monotonic() + state["interval"]
            while time.monotonic() < due and chosen():
                time.sleep(STEP)


def spawn(database: str, interval: int) -> None:
    token = new_id()
    write_snapshot(marker(database), json.dumps(dict(interval=interval, version=__version__, token=token)))
    # The process belongs to the person, not to the assistant session or issue that a command ran in.
    env = {key: value for key, value in os.environ.items() if not key.startswith("DAILIES_")}
    process = subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            BOOTSTRAP,
            str(Path(__file__).resolve().parent.parent),
            database,
            token,
        ],
        env=env,
        cwd=root(database),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    # Reap the process if this command is part of a long-lived one.
    Thread(target=process.wait, daemon=True).start()


def wait_until(database: str, expected: bool, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while running(database) is not expected:
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True


def start(database: str, interval: int) -> str:
    """Start syncing, or change how often it happens. Starting twice changes nothing."""
    state = wanted(database)
    current = state and state["interval"] == interval and state["version"] == __version__
    if current and running(database):
        return "already running"
    if running(database):
        stop(database)
    spawn(database, interval)
    if not wait_until(database, True, START_WAIT):
        marker(database).unlink(missing_ok=True)
        raise Error("Background sync did not start. Run dailies sync run to see why.")
    return "started"


def stop(database: str) -> str:
    was = wanted(database) is not None or running(database)
    marker(database).unlink(missing_ok=True)
    require(
        wait_until(database, False, STOP_WAIT),
        "Background sync stops when its current sync ends. Check dailies sync status.",
    )
    return "stopped" if was else "already stopped"


def describe(database: str) -> dict:
    state = wanted(database)
    return dict(
        wanted=state is not None,
        running=running(database),
        interval=state["interval"] if state else None,
    )


def revive(path: str) -> None:
    """Start again after a restarted computer, a crash or an update. Never disturb the command itself."""
    if os.environ.get("DAILIES_SESSION"):
        return  # What an assistant starts can be confined to its own sandbox.
    try:
        database = str(Path(path).expanduser().absolute())
        state = wanted(database)
        if not state or time.time() - marker(database).stat().st_mtime < SETTLE:
            return
        if state["version"] != __version__ or not running(database):
            spawn(database, state["interval"])
    except (OSError, RuntimeError, sqlite3.Error):
        pass  # A path with an unknown home folder is a RuntimeError. The command itself reports it.
