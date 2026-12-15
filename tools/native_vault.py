"""Verify cross-process OS key custody on disposable GitHub-hosted runners only."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from dailies import vault


def exercise():
    if os.getenv("RUNNER_ENVIRONMENT") != "github-hosted" or os.getenv("GITHUB_ACTIONS") != "true":
        raise SystemExit("This test requires an ephemeral GitHub-hosted runner.")
    with TemporaryDirectory() as folder:
        root = Path(folder) / "test.vault"

        def run(*args):
            return subprocess.run(
                [sys.executable, "-m", "dailies", *args],
                env=dict(os.environ, DAILIES_DB=str(root)),
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            ).stdout

        run("vault-create", str(root))
        (file,) = root.glob("*.cipher")
        try:
            run("plan", "TEST-1", "Synthetic activity")
            assert "Synthetic activity" in run("list", "--json")
        finally:
            vault.backend().delete_password(vault.SERVICE, file.stem)
        try:
            run("list")
        except subprocess.CalledProcessError as error:
            assert "Protected workspace locked" in error.stderr
        else:
            raise AssertionError("Unexpected access after synthetic key removal.")
        print("Native service creation, reopen and locked state passed.")


if __name__ == "__main__":
    exercise()
