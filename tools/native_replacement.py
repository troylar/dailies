"""Synthetic recipient replacement under one disposable runner account."""

import os
import re
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dailies import vault
from tools import installed_progress

# Only these locally created vaults generate keys. The copied snapshot reuses
# the original archive key. Never discover targets from delivered files.
TARGETS = (
    "lost/original.vault",
    "lost/incomplete.backup.vault",
    "replacement/incomplete.vault",
    "lost/gap-control.vault",
    "lost/snapshot.backup.vault",
    "replacement/restored.vault",
)


def remove(ring, service, name):
    if ring.get_password(service, name) is not None:
        ring.delete_password(service, name)
    assert ring.get_password(service, name) is None


@contextmanager
def managed_keys(root, ring):
    @contextmanager
    def custody(role):
        yield
        if role == "original":
            (active,) = (root / TARGETS[0]).glob("*.cipher")
            assert re.fullmatch("[0-9a-f]{32}", active.stem)
            assert ring.get_password(vault.SERVICE, active.stem) is not None
            remove(ring, vault.SERVICE, active.stem)

    try:
        yield custody
    finally:
        with ExitStack() as cleanup:
            for target in TARGETS:
                folder = root / target
                if not folder.exists():
                    continue
                assert folder.resolve() == folder
                service = vault.SERVICE + (".backup" if vault.archive(folder) else "")
                for path in folder.iterdir():
                    if re.fullmatch(r"[0-9a-f]{32}\.(cipher|snapshot|staged)", path.name):
                        cleanup.callback(remove, ring, service, path.stem)


def main():
    if not (
        __debug__
        and sys.flags.isolated
        and sys.platform in {"linux", "darwin"}
        and os.getenv("GITHUB_ACTIONS") == "true"
        and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted"
    ):
        raise SystemExit("Requires isolated Python on a disposable hosted Linux or macOS runner.")
    from tests.test_folder_pilot import FolderPilot

    case = FolderPilot("test_resume_on_replacement_recipient")
    with TemporaryDirectory() as temp, patch.dict(os.environ, DAILIES_USER="Sam"):
        root = Path(temp).resolve()
        with managed_keys(root, vault.backend()) as custody:
            case.exercise_replacement(root, installed_progress.invoke, custody)
    print("Native recipient replacement passed key loss, restore, grant rotation, replay and cleanup.")
