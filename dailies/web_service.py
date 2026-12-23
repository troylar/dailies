"""Local dashboard lifecycle. A private file lock lives exactly as long as the worker."""

import errno
import fcntl
import json
import os
import socket
import stat
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from threading import Thread

from . import seen, web
from .publishing import write_snapshot
from .tracker import require

START_FAILED = "Dashboard did not start. Check the port or run dailies web in the foreground."
PRIVATE = "Use a private local dashboard state directory."
PORT_BUSY = "Dashboard port is already in use. Choose another port or omit --port."
FAILED_BIND = b"\0\0"


def folder_identity(path, trust=None, recipient=None):
    if recipient:
        return seen.digest("encrypted-team-folder", path, trust, recipient)
    if trust:
        return seen.digest("signed-team-folder", path, trust)
    return seen.digest("team-folder", path) if path else None


def private_root(path):
    root = seen.folder(path, "web", "local", area="web")
    # Inspect each component below home before creating the next. A shared
    # or redirected state tree must never become the control directory.
    parent = Path.home()
    for name in root.relative_to(parent).parts + ("live",):
        parent = parent / name
        parent.mkdir(mode=0o700, exist_ok=True)
        info = parent.lstat()
        forbidden = 0o077 if parent.is_relative_to(root.parent) else 0o022
        require(
            stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & forbidden,
            PRIVATE,
        )
    return root


def running(root):
    fd = os.open(root / "live", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
    return False


def worker(root, channel):
    """Take the lease before signaling readiness. Never accept lifecycle requests over HTTP."""
    with channel, seen.locked_folder(root / "live"):
        with channel.makefile("rb") as stream:
            path, options = json.loads(stream.readline(65536))

        def run(http):
            http.timeout = 0.25
            http.daemon_threads = False
            channel.sendall(http.server_port.to_bytes(2, "big"))
            # An interrupted launcher must not leave an unacknowledged server.
            if channel.recv(1) == b"1":
                channel.close()
                while (root / "running.json").exists():
                    http.handle_request()

        try:
            web.serve(path, **options, run=run)
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE or channel.fileno() < 0:
                raise
            channel.sendall(FAILED_BIND)


def spawn(root, path, options):
    parent, child = socket.socketpair()
    with parent, child:
        parent.settimeout(15)
        # Use the same installation even when called from another checkout.
        bootstrap = (
            "import socket,sys,pathlib;sys.path.insert(0,sys.argv[1]);"
            "from dailies.web_service import worker;"
            "worker(pathlib.Path.cwd(),socket.socket(fileno=int(sys.argv[2])))"
        )
        process = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                bootstrap,
                str(Path(__file__).resolve().parent.parent),
                str(child.fileno()),
            ],
            pass_fds=(child.fileno(),),
            start_new_session=True,
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        # Reap the worker if this CLI is embedded in a long-lived process.
        Thread(target=process.wait, daemon=True).start()
        child.close()
        # Keep workspace names and team paths off the command line.
        parent.sendall(json.dumps([str(path), options]).encode() + b"\n")
        data = parent.recv(2, socket.MSG_WAITALL)
        require(len(data) == 2, START_FAILED)
        require(data != FAILED_BIND, PORT_BUSY)
        state = dict(
            port=int.from_bytes(data, "big"),
            edit=options["edit"],
            demo=options["demo"],
            team=bool(options["team_folder"]),
        )
        if state["team"]:
            state["folder"] = folder_identity(
                options["team_folder"], options.get("team_trust"), options.get("recipient_key")
            )
        write_snapshot(root / "running.json", json.dumps(state))
        parent.sendall(b"1")
        state.pop("folder", None)
        return state


def control(root, action, path, options):
    marker = root / "running.json"
    if not running(root):
        if action != "start":
            return None
        return spawn(root, path, options)
    if action == "stop":
        marker.unlink(missing_ok=True)
        deadline = time.monotonic() + 10
        while running(root):
            require(time.monotonic() < deadline, "Shutdown still pending. Check dailies web status.")
            time.sleep(0.05)
        return None
    require(
        marker.is_file() and not marker.is_symlink(), "Dashboard is starting or stopping. Retry shortly."
    )
    try:
        state = json.loads(marker.read_text())
    except ValueError:
        state = None
    require(
        isinstance(state, dict)
        and state.keys() - {"folder"} == {"port", "edit", "team", "demo"}
        and type(state["port"]) is int
        and 1 <= state["port"] <= 65535
        and all(type(state[k]) is bool for k in ("edit", "team", "demo")),
        "Invalid dashboard state. Run dailies web stop.",
    )
    expected = folder_identity(
        options["team_folder"], options.get("team_trust"), options.get("recipient_key")
    )
    recorded = state.pop("folder", None)
    require(
        recorded is None or (state["team"] and isinstance(recorded, str) and len(recorded) == 64),
        "Invalid dashboard state. Run dailies web stop.",
    )
    if action == "start":
        require(
            state["team"] == bool(expected)
            and recorded == expected
            and options["port"] in (0, state["port"])
            and options["edit"] == state["edit"]
            and options["demo"] == state["demo"],
            "Dashboard already running. Check dailies web status or stop it before changing options.",
        )
    return state


def command(path, action, as_json, **options):
    require(action == "start" or not any(options.values()), "Server options apply only to start.")
    require(not options["demo"] or not (options["edit"] or options["team_folder"]), "Use the demo alone.")
    require(0 <= options["port"] <= 65535, "Choose a port from 0 to 65535.")
    path = Path(path).expanduser().absolute()
    require(not options.get("team_trust") or options["team_folder"], "Use --team-trust with --team-folder.")
    require(
        not options.get("recipient_key") or options.get("team_trust"),
        "Use --recipient-key with --team-trust.",
    )
    for name in ("team_folder", "team_trust", "recipient_key"):
        if options.get(name):
            path_option = Path(options[name]).expanduser()
            options[name] = str(path_option.resolve() if name == "team_folder" else path_option.absolute())
    launch = action == "start" and not options["no_open"] and not as_json
    options["no_open"] = True
    root = private_root(path)
    with seen.locked_folder(root):
        state = control(root, action, path, options)
    result = dict(running=bool(state))
    message = "Dailies · Background dashboard stopped"
    if state:
        url = f"http://127.0.0.1:{state['port']}/"
        url += "#view=team&tour=team" if state["demo"] else "#view=team" if state["team"] else "now"
        result.update(state, url=url)
        mode = "demo" if state["demo"] else "editing enabled" if state["edit"] else "read-only"
        message = f"Dailies · {url} · {mode} · stop with dailies web stop"
        if launch:
            webbrowser.open(url)
    print(json.dumps(result) if as_json else message)
    return 0
