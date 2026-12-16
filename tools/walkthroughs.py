"""Exercise marked shell snippets in disposable directories with an installed dailies."""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from tools.assistant_walkthrough import check_assistants

ROOT = Path(__file__).resolve().parents[1]
BLOCK = re.compile(r"<!-- walkthrough -->\s+" + chr(96) * 3 + r"sh\n(.*?)\n" + chr(96) * 3, re.S)
CHECKS = {
    "features": """set -- "$TMPDIR"/*/launch.db
test "$#" = 1 && test -f "$1" || exit 1
export DAILIES_DB="$1"
dailies rollup API-1 WEB-2 QA-3 OPS-4 DOC-5 --json > launch.json
python - <<'CHECK'
import json
import os
from pathlib import Path
from dailies import web

group = json.loads(Path("launch.json").read_text())
assert (group["done"], group["total"], group["delivered"], group["issues"]) == (2, 6, 0, 5)
assert group["order"]["first"] == ["API-1", "OPS-4", "QA-3"]
assert group["order"]["after"] == [{"key": "WEB-2", "needs": ["API-1"]}]
assert group["serial"] is group["parallel"] is group["order"]["seconds"] is None
assert {m["key"] for m in group["members"] if m["status"] == "blocked"} == {"OPS-4"}
query = "view=briefing&watch=API-1&watch=WEB-2&watch=QA-3&watch=OPS-4&watch=DOC-5"
snapshot = web.view(Path(os.environ["DAILIES_DB"]), query, None, False)[2]
assert snapshot["briefing"]["watch"] == group
CHECK""",
    "assistants": "dailies init --check --all && test -s .agents/skills/dailies/SKILL.md && test -s .kiro/skills/dailies/SKILL.md && test -s .claude/skills/dailies/SKILL.md",
    "changelog": """dailies changelog GH-52 --demo --limit 6 --json | python -c 'import json,sys; data=json.load(sys.stdin); assert data["done"]==6 and len(data["entries"])==6'""",
    "milestones": """dailies milestones show Portal --json | python -c 'import json,sys; d=json.load(sys.stdin); assert d["totals"]["percent"]==33 and d["milestones"][0]["blocked"]==1 and d["approved"]=="v1"'""",
    "start": 'test -s "$workdir/update.html"\ndailies show APP-42 --json | python -c \'import json,sys; d=json.load(sys.stdin); assert d["done"]==d["total"]==2\'',
    "working-day": """test -s "$day/handoff.html"
dailies show APP-42 --json |
python -c 'import json,sys; feature=json.load(sys.stdin); assert feature["done"]==feature["total"]==2'
dailies timeline APP-42 | grep -q 'Request review after pushing'""",
    "agents": "dailies attention UI-7 | grep -q 'Need sample draft'",
    "team-dashboard": 'test "$(find "$shared" -name "dailies-*.json" | wc -l)" -eq 2',
    "teams": "dailies gate WEB-8",
    "recovery": """DAILIES_DB="$workdir/restored.db" dailies timeline DEMO-6 --json |
python -c 'import json,sys; events=json.load(sys.stdin)["events"]; assert [e["detail"] for e in events if e["kind"]=="note"]==["Recorded before the backup"]'
DAILIES_DB="$workdir/original.db" dailies timeline DEMO-6 | grep -q 'Recorded after the backup'""",
    "policies": """dailies policy status Portal --json | python -c 'import json,sys; d=json.load(sys.stdin); assert d["rollout"]==43 and d["revision"]=="1" and not d["hold"]'
dailies timeline WEB-8 | grep -q 'Ready for review'
DAILIES_DB="$workdir/practice.db" dailies gate WEB-8 --json | python -c 'import json,sys; d=json.load(sys.stdin); assert d["passed"] and d["rollout"]==43 and d["assurance"]=="local"'
status=0
dailies gate WEB-8 --json > gate.json || status=$?
test "$status" = 1
python -c 'import json; d=json.load(open("gate.json")); assert not d["passed"] and d["rollout"]==43 and not d["hold"]'
dailies sharing status --json | python -c 'import json,sys; d=json.load(sys.stdin); assert d["publication"]=="paused" and d["active"]==1 and d["pauses"][0]["reason"]=="restore" and d["pending_projects"]==[]'
if dailies events --feature WEB-8 > feed.txt 2> pause.txt; then exit 1; fi
test ! -s feed.txt
grep -q 'Publication paused' pause.txt
DAILIES_DB="$workdir/practice.db" dailies events --feature WEB-8 --kind stage | python -c 'import json,sys; decisions=[d["data"]["decision"] for d in map(json.loads,sys.stdin) if "decision" in d["data"]]; assert [d["rollout"] for d in decisions]==[41]'""",
    "pilot": 'test ! -e "$DAILIES_DB"',
    "reports": "grep -q 'Publish a client update' sample.html && test -s sample.md",
    "hooks": 'test -z "$(dailies hook build-log --feature API-12 --kind record -- python examples/summary.py)"',
}


def main():
    check_assistants()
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
            if path.stem in ("pilot", "features"):
                env["TMPDIR"] = folder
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
