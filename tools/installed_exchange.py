"""Exchange synthetic public reports between installed wheels on native CI runners."""

import argparse
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from dailies import team, team_view
from dailies.storage import Store

PLATFORMS = {"linux": "Linux", "darwin": "macOS", "win32": "Windows"}
NOW = 1_780_000_000
TITLE = "Résumé · Manila 東京"
PROJECT = "Portal"
PRIVATE = "private journal entry"


def publish(destination, owner):
    destination.mkdir()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        store = Store(root / "día.db", clock=lambda: NOW)
        with closing(store.db):
            store.write("LOCAL", "plan", owner, title="Excluded", project="Private", refs=[])
            store.write("APP-1", "plan", owner, title=TITLE, project=PROJECT, refs=["dailies:portal"])
            store.write("APP-1", "note", owner, detail=PRIVATE)
            store.write("APP-1", "add", owner, name="Check the release")
            store.write("APP-1", "start", owner, id=1)
            for revision in (1, 2):
                if revision == 2:
                    store.write("APP-1", "done", owner, id=1)
                result = team.publish(store, root, [PROJECT], owner, include_roadmap=True)
                assert result["revision"] == revision and result["issues"] == 1
                data = Path(result["file"]).read_bytes()
                assert PRIVATE.encode() not in data and b"Excluded" not in data
                (destination / Path(result["file"]).name).write_bytes(data)


def check(reader, revision, incomplete=False):
    reports, warnings = reader.read(NOW)
    assert len(warnings) == (len(PLATFORMS) if incomplete else 0), warnings
    assert len(reports) == len(PLATFORMS)
    assert {r["owner"] for r in reports} == set(PLATFORMS.values())
    for report in reports:
        assert report["version"] == 2 and report["revision"] == revision
        (issue,) = report["issues"]
        assert issue["title"] == TITLE and issue["project"] == PROJECT
        assert issue["done"] == revision - 1 and issue["total"] == 1
    board = team_view.dashboard(reports, warnings, NOW, {})
    assert board["count"] == 1 and len(board["items"][0]["records"]) == len(PLATFORMS)
    assert board["totals"] == dict(total=1, done=revision - 1, blocked=0, disputed=0)


def receive(source, root):
    folder = root / "Données 東京"
    folder.mkdir()
    local = root / "Local edits.txt"
    local.write_bytes(b"preserve")
    reader = team.Folder(folder)
    first = {}
    second = {}
    paths = list(source.glob("dailies-*.json"))
    assert len(paths) == 2 * len(PLATFORMS), "Expected two reports from each publisher"
    owners = {}
    for path in paths:
        report = team.read_file(path)
        publisher = report["source"]
        assert owners.setdefault(publisher, report["owner"]) == report["owner"]
        revision = report["revision"]
        assert revision in (1, 2)
        assert path.name == f"dailies-{publisher}-{revision % 2}.json"
        files = first if revision == 1 else second
        files[publisher] = path.read_bytes()
    assert len(first) == len(PLATFORMS) and first.keys() == second.keys()
    expected = {}
    for publisher, data in first.items():
        target = folder / f"dailies-{publisher}-1.json"
        expected[target] = data
        target.write_bytes(data)
    check(reader, 1)
    for publisher, latest in second.items():
        (folder / f"dailies-{publisher}-0.json").write_bytes(latest[:32])
    check(reader, 1, incomplete=True)
    check(team.Folder(folder), 1, incomplete=True)
    for publisher, latest in second.items():
        temporary = folder / "sync.part"
        temporary.write_bytes(latest)
        target = folder / f"dailies-{publisher}-0.json"
        temporary.replace(target)
        expected[target] = latest
        duplicate = folder / f"dailies-{publisher}-copy.json"
        duplicate.write_bytes(latest)
        expected[duplicate] = latest
    check(reader, 2)
    check(team.Folder(folder), 2)
    # Deliver the old generation alone after the newer generation was observed.
    for path in list(expected):
        if not path.name.endswith("-1.json"):
            path.unlink()
    reports, warnings = reader.read(NOW)
    assert len(warnings) == len(PLATFORMS) and all("Delayed snapshot" in w for w in warnings)
    assert len(reports) == len(PLATFORMS) and all(r["revision"] == 2 for r in reports)
    for path, data in expected.items():
        if not path.exists():
            path.write_bytes(data)
    check(reader, 2)
    check(team.Folder(folder), 2)
    assert {p: p.read_bytes() for p in folder.iterdir()} == expected
    assert local.read_bytes() == b"preserve" and set(root.iterdir()) == {folder, local}


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run this check with assertions enabled.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["publish", "receive"])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    platform = PLATFORMS[sys.platform]
    if args.action == "publish":
        publish(args.folder, platform)
        print(f"{platform} published two synthetic revisions")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            receive(args.folder, Path(tmp))
        print(f"{platform} read all three publishers and recovered after an interrupted copy")
