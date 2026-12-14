"""Stable PyPI version checks and explicit, version-pinned CLI updates."""

import json
import os
import re
import subprocess
import sys
import time
from http.client import HTTPException
from pathlib import Path
from urllib.request import urlopen

from . import __version__, recovery
from .publishing import write_snapshot
from .seen import locked_folder
from .tracker import Error, require

INDEX = "https://pypi.org/pypi/dailies-tracker/json"
STABLE = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")
DAY = 86400


def version_key(version):
    return tuple(map(int, version.split(".")[:3]))


def latest_release():
    with urlopen(INDEX, timeout=5) as response:
        releases = json.loads(response.read(2_000_000))["releases"]
    return max(
        (
            version
            for version, files in releases.items()
            if STABLE.fullmatch(version)
            and any(f["packagetype"] == "bdist_wheel" and f["yanked"] is False for f in files)
        ),
        key=version_key,
    )


def lookup(automatic):
    """Cache the lookup, never the comparison, across upgrades and dashboard restarts."""
    root = Path.home() / ".cache" / "dailies"
    path = root / "pypi.json"
    with locked_folder(root):
        now = int(time.time())
        if automatic:
            try:
                cached = json.loads(path.read_text())
                if 0 <= now - cached["checked"] < DAY and (
                    cached["latest"] is None or STABLE.fullmatch(cached["latest"])
                ):
                    return cached
            except (OSError, ValueError, TypeError, KeyError):
                pass
        try:
            latest = latest_release()
        except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            latest = None
        result = dict(checked=now, latest=latest)
        write_snapshot(path, json.dumps(result))
        return result


def check(automatic=False):
    try:
        result = lookup(automatic)
    except OSError:
        result = dict(checked=int(time.time()), latest=None)
    latest = result["latest"]
    if latest is None:
        status = "unavailable"
    elif latest == __version__:
        status = "current"
    elif version_key(latest) >= version_key(__version__):
        status = "available"
    else:
        status = "ahead"
    return dict(result, installed=__version__, status=status)


def install_command(version):
    prefix = Path(sys.prefix)
    package = f"dailies-tracker=={version}"
    if (prefix / "uv-receipt.toml").is_file():
        root = subprocess.run(["uv", "tool", "dir"], capture_output=True, text=True, check=False)
        require(
            root.returncode == 0
            and (Path(root.stdout.strip()) / "dailies-tracker").resolve() == prefix.resolve(),
            "The active uv tool directory differs. Update with the original installer.",
        )
        return ["uv", "tool", "install", "--upgrade", package]
    if (prefix / "pipx_metadata.json").is_file():
        raise Error("Use pipx upgrade dailies-tracker in the original pipx environment.")
    require(
        sys.prefix != sys.base_prefix,
        "Use your system package manager or install in a virtual environment.",
    )
    return [sys.executable, "-m", "pip", "install", "--upgrade", package]


def command(path, apply, as_json):
    result = check()
    latest = result["latest"]
    status = result["status"]
    if as_json:
        print(json.dumps(result))
        return int(status == "unavailable")
    require(latest, "Could not check PyPI. Check your connection and retry with dailies update.")
    print(f"Dailies {__version__}  ·  Latest stable on PyPI {latest}")
    if apply:
        require(
            status == "available" and apply == latest,
            "Run dailies update and choose the newer stable version.",
        )
        require(
            not (os.getenv("DAILIES_SESSION") or os.getenv("DAILIES_FEATURE")),
            "Run the updater outside the assistant session.",
        )
        args = install_command(latest)
        db = Path(path).expanduser()
        if db.is_file():
            backup = db.with_name(f"{db.name}.before-{latest}-{time.time_ns()}.bak")
            recovery.snapshot(db, backup)
            print(f"Backup · {backup}", flush=True)
        require(
            subprocess.run(args).returncode == 0,
            "Update failed. Check the installer output and dailies --version.",
        )
        print("Restart the dashboard, verify dailies --version and recheck installed skills.")
    elif status == "available":
        print(f"Stop running Dailies processes, then run dailies update --apply {latest}")
    elif status == "ahead":
        print("Your build is ahead of the latest stable release.")
    else:
        print("You have the latest stable release.")
