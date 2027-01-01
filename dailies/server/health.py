"""What is wrong with a server, for the person who runs it. Nothing here is ever sent to a browser.

A failure means that the server cannot do its work. A warning means that it will not be able to soon,
or that it could not be rebuilt. A late backup is a warning, so a container is never restarted for it.
"""

import shutil
import time
from collections.abc import Callable
from pathlib import Path

from ..tracker import Error
from . import serve, sqlite_backups, sqlite_upgrades, tls
from .settings import Settings

CERTIFICATE_DAYS = 14
LEAST_FREE = 2**30


def answers(settings: Settings) -> str | None:
    try:
        return None if serve.healthy(settings) else "The server does not answer."
    except (Error, OSError) as exc:
        return f"The server does not answer. {exc}"


def data(folder: Path, *, full: bool) -> list[str]:
    failures = []
    if not sqlite_upgrades.access_readable(folder / sqlite_backups.ACCESS):
        failures.append("The access file cannot be read, so nobody can sign in. Restore a backup.")
    if full:
        failures += [
            f"{name} cannot be read. Restore its file from a backup."
            for name in sqlite_upgrades.unreadable(folder)
        ]
    return failures


def backups(settings: Settings, clock: Callable[[], float]) -> tuple[list[str], dict]:
    try:
        from .backups import Backups

        found = Backups(settings, clock=clock).list()
    except Exception as error:
        detail = str(error) if isinstance(error, Error) else type(error).__name__
        return [f"The backups cannot be looked at. {detail}"], {}
    complete = [each for each in found if not each.incomplete]
    warnings, facts = [], {}
    if found and found[-1].incomplete:
        warnings.append("The newest backup is incomplete. See dailies-server log show --refused.")
    if not complete:
        warnings.append("There is no complete backup yet.")
    else:
        hours = int((clock() - complete[-1].made) // 3600)
        facts["backup_age_hours"] = hours
        if hours >= 2 * settings["backups.every_hours"]:
            warnings.append(f"The newest complete backup is {hours} hours old.")
    return warnings, facts


def disk(folder: Path) -> tuple[list[str], dict]:
    """A backup holds a copy of the data and an encrypted file at once."""
    held = sum(path.stat().st_size for path in folder.rglob("*.db") if path.is_file())
    free = shutil.disk_usage(folder).free
    low = free < max(LEAST_FREE, 3 * held)
    return (["Little disk space is left."] if low else []), dict(free_disk_mib=free // 2**20)


def certificates(settings: Settings) -> tuple[list[str], dict]:
    warnings, facts = [], {}
    own = settings.certificate or settings.folder / "self-signed.crt"
    for name, path in (
        ("certificate_days", own),
        ("quantum_certificate_days", settings.quantum_certificate),
    ):
        if not path:
            continue
        try:
            days = tls.days_left(path)
        except (Error, OSError):
            warnings.append(f"The certificate at {path} cannot be read.")
            continue
        facts[name] = days
        if days < CERTIFICATE_DAYS:
            warnings.append(f"The certificate at {path} ends in {days} days. Renew it, then restart.")
    return warnings, facts


def report(settings: Settings, *, full: bool = True, clock: Callable[[], float] = time.time) -> dict:
    """With full unset, check only what a restart could fix."""
    failures = [each for each in [answers(settings)] if each] + data(settings.folder, full=full)
    warnings: list[str] = []
    facts: dict = {}
    if full:
        checks = [certificates(settings)]
        if settings.folder.is_dir():
            checks.append(disk(settings.folder))
        if settings["backups.to"]:
            checks.append(backups(settings, clock))
        for found, known in checks:
            warnings += found
            facts |= known
    return dict(failures=failures, warnings=warnings, facts=facts)
