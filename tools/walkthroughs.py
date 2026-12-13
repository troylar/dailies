"""Exercise marked shell snippets in disposable directories with an installed dailies."""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BLOCK = re.compile(r"<!-- walkthrough -->\s+" + chr(96) * 3 + r"sh\n(.*?)\n" + chr(96) * 3, re.S)
CHECKS = {
    "milestones": """dailies milestones show Portal --json | python -c 'import json,sys; d=json.load(sys.stdin); assert d["totals"]["percent"]==33 and d["milestones"][0]["blocked"]==1 and d["approved"]=="v1"'""",
    "start": 'test -s "$workdir/update.html"\ndailies show APP-42 --json | python -c \'import json,sys; d=json.load(sys.stdin); assert d["done"]==d["total"]==2\'',
    "agents": "dailies attention UI-7 | grep -q 'Need sample draft'",
    "teams": "dailies gate WEB-8",
    "reports": "grep -q 'Publish a client update' sample.html && test -s sample.md",
    "hooks": 'test -z "$(dailies hook build-log --feature API-12 --kind record -- python examples/summary.py)"',
}


def main():
    for path in sorted((ROOT / "docs").glob("*.md")):
        chunks = BLOCK.findall(path.read_text(encoding="utf-8"))
        if not chunks:
            if path.stem in CHECKS:
                raise ValueError(f"Missing walkthrough in {path}")
            continue
        if path.stem == "teams":
            chunks.insert(1, 'status=0; dailies gate WEB-8 || status=$?; test "$status" = 1')
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)
            shutil.copytree(ROOT / "examples", dest / "examples")
            env = {
                "PATH": os.environ["PATH"],
                "HOME": folder,
                "DAILIES_DB": str(dest / "practice.db"),
                "DAILIES_USER": "Riley",
                "workdir": folder,
            }
            script = "\n".join([*chunks, CHECKS.get(path.stem, "true")])
            result = subprocess.run(
                ["bash", "-euo", "pipefail", "-c", script],
                cwd=dest,
                env=env,
                text=True,
                capture_output=True,
                timeout=60,
            )
            if result.returncode:
                raise SystemExit(f"{path.name}\n{result.stdout}\n{result.stderr}")
            print(f"Passed {path.name}")


if __name__ == "__main__":
    main()
