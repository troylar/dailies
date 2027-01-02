"""Tell a shared server what is running here, when it was last alive and how it ended.

Reporting never changes what the command does. Its output and exit code stay as they were, and a server
that cannot be reached is only mentioned.
"""

import random
import signal
import subprocess
import sys
import threading
import uuid
from collections.abc import Callable
from pathlib import Path

from . import hooks
from .tracker import Error

# The server calls a run quiet after ten minutes without word.
EVERY = 120
Send = Callable[..., object]  # send(tool, arguments, keep=False)


def here(directory: str = ".") -> dict:
    """Name this worktree's folder and branch. Never a path, and never this computer's name."""
    asked = ["git", "-C", directory, "rev-parse", "--show-toplevel", "--abbrev-ref", "HEAD"]
    try:
        done = subprocess.run(asked, capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    lines = done.stdout.splitlines()
    if done.returncode or len(lines) != 2:
        return {}
    found = dict(worktree=Path(lines[0]).name)
    # A detached checkout has no branch to name.
    return found if lines[1] == "HEAD" else found | dict(branch=lines[1])


def pause(every: float) -> float:
    """Wait a little longer than `every`, so that many runs do not all speak at the same moment."""
    return every * (1 + random.random() / 4)


def say(text: str) -> None:
    print(f"dailies · {text}", file=sys.stderr)


def wrap(
    argv: list[str],
    send: Send,
    name: str,
    *,
    run: str = "",
    about: dict | None = None,
    spawn=subprocess.Popen,
    every: float = EVERY,
) -> int:
    """Run a command and report it as a live run. Return the command's own exit code."""
    run = run or uuid.uuid4().hex
    told = set()

    def tell(tool: str, arguments: dict, *, keep: bool = False) -> None:
        try:
            send(tool, arguments, keep=keep)
        except Error as error:
            if str(error) not in told:  # Once is enough for an outage that lasts.
                told.add(str(error))
                say(f"not reported: {error}")

    stopping = threading.Event()
    previous = signal.getsignal(signal.SIGTERM)
    handled = threading.current_thread() is threading.main_thread() and previous != signal.SIG_IGN
    if handled:
        signal.signal(signal.SIGTERM, lambda number, frame: stopping.set())
    result, code, child = "failed", 127, None
    try:
        tell("run_start", dict(run=run, name=name) | here() | (about or {}), keep=True)
        try:
            if stopping.is_set():  # Stopped while the start was being reported.
                raise KeyboardInterrupt
            child = spawn(hooks.command(argv))
            waited, due = 0.0, pause(every)
            while not stopping.is_set():
                try:
                    code = child.wait(timeout=min(1, every))
                    break
                except subprocess.TimeoutExpired:
                    waited += min(1, every)
                    if waited >= due:
                        tell("run_heartbeat", dict(run=run))
                        waited, due = 0.0, pause(every)
            if stopping.is_set():
                raise KeyboardInterrupt
            if code < 0:
                code = 128 - code
            result = "passed" if code == 0 else "failed"
        except KeyboardInterrupt:
            result, code = "cancelled", 143 if stopping.is_set() else 130
            if child and child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
        except OSError as error:
            print("dailies:", error, file=sys.stderr)
        tell("run_finish", dict(run=run, result=result, data=dict(exit=code)), keep=True)
        say(f"{name} · {result}")
    finally:
        if handled:
            signal.signal(signal.SIGTERM, previous)
    return code
