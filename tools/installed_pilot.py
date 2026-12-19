"""Require both offline handoff rehearsals to pass against the installed distribution."""

import sys
import tomllib
import unittest
from importlib.metadata import distribution
from pathlib import Path


def main():
    if not sys.flags.isolated or not __debug__:
        raise SystemExit("Use python -I with assertions enabled.")

    import dailies

    root = Path(__file__).resolve().parents[1]
    expected = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    package = distribution("dailies-tracker")
    installed = Path(package.locate_file("dailies/__init__.py")).resolve()
    if (
        Path(dailies.__file__).resolve() != installed
        or installed.is_relative_to(root / "dailies")
        or package.version != expected
        or dailies.__version__ != expected
    ):
        raise SystemExit("Install the matching candidate wheel outside the source package.")

    source = root / "dailies"
    for file in source.rglob("*"):
        relative = file.relative_to(source)
        if file.is_file() and "__pycache__" not in relative.parts:
            candidate = installed.parent / relative
            if not candidate.is_file() or candidate.read_bytes() != file.read_bytes():
                raise SystemExit(f"Installed package differs from the candidate at {relative}.")

    # Resolve the regular dailies package before exposing the checkout's test fixtures.
    sys.path.insert(0, str(root))
    from tests.test_folder_pilot import FolderPilot

    if sys.argv[1:] == ["--native-replacement"]:
        from tools.native_replacement import main as native_replacement

        native_replacement()
        return
    if sys.argv[1:]:
        raise SystemExit("Unexpected pilot argument.")

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(FolderPilot)
    required = {"test_handoff_and_replacement", "test_resume_on_replacement_recipient"}
    if not required.issubset(unittest.defaultTestLoader.getTestCaseNames(FolderPilot)):
        raise SystemExit("Both handoff and replacement cases are required.")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped or result.expectedFailures:
        raise SystemExit("Installed folder pilot failed or did not run fully.")
    print(f"Installed Dailies {expected} passed both offline handoff and recipient replacement.")


if __name__ == "__main__":
    main()
