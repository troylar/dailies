"""The plan is independent of update timestamps, publication order and private pins."""

import io
import json
import os
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, display, roadmap, team, team_view, web
from dailies.storage import Store
from dailies.tracker import Error


class Planning(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "local.db"
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        for key in "ABC":
            self.store.write(key, "plan", "dev", title=key, refs=["dailies:work-" + key.lower()])

    def command(self, *args):
        output = io.StringIO()
        with patch.dict(os.environ, DAILIES_DB=str(self.path)), redirect_stdout(output):
            self.assertIn(cli.main(list(args)), (0, None))
        return output.getvalue()

    def test_order(self):
        self.command(
            "roadmap",
            "B",
            "--rank",
            "2",
            "--priority",
            "P1",
            "--start",
            "2028-02-29",
            "--field",
            "owner=Me",
        )
        self.command("roadmap", "B", "--due", "2028-03-01")
        self.command("roadmap", "C", "--rank", "1", "--priority", "P1", "--due", "2028-03-10")
        self.store.write("A", "note", "bot", detail="Routine review")
        self.store.write("B", "note", "bot", detail="An update")
        for sort, expected in [("roadmap", "CBA"), ("priority", "BCA"), ("start", "BAC"), ("due", "BCA")]:
            rows = json.loads(self.command("list", "--sort", sort, "--json"))
            self.assertEqual("".join(r["key"] for r in rows), expected)
            with patch.object(web, "PAGE_SIZE", 1):
                for page, key in enumerate(expected):
                    data = web.portfolio(
                        self.store,
                        dict(sort=sort, page=page),
                        self.store.clock(),
                        "dev",
                        None,
                        {"A": "pinned"},
                    )
                    self.assertEqual(data["rows"][0]["key"], key)
                    self.assertNotIn("owner", str(data["rows"]))
        now = time.time()
        full = list(display.board(rows, now))
        for offset in range(len(full)):
            window, start, count = display.board_window(rows, now, offset, 3)
            self.assertEqual((window, count), (full[start : start + 3], len(full)))
        self.assertIn("owner=Me", self.command("show", "B"))
        self.assertIn("Rank 2", self.command("list"))
        self.command("roadmap", "B", "--clear", "owner", "--clear", "due")
        self.assertEqual(
            roadmap.current(self.store.read("B").events), dict(rank=2, priority="P1", start="2028-02-29")
        )
        self.command("roadmap", "B", "--clear", "priority", "--clear", "start", "--clear", "rank")
        self.assertNotIn("roadmap", json.loads(self.command("show", "B", "--json")))

    def test_rejected_edits_are_atomic(self):
        for opts in [
            dict(rank=True),
            dict(rank=0),
            dict(start="2027-02-29"),
            dict(due="20270101"),
            dict(priority="high"),
            dict(start="2028-01-01", due="2027-01-01"),
            dict(field=["rank=4"]),
            dict(field=["a="]),
            dict(field=["a=x", "a=y"]),
            dict(field=["a=x"], clear=["a"]),
            dict(field=[f"x{i}=x" for i in range(17)]),
            {},
        ]:
            with self.assertRaises(Error):
                self.store.write("A", "roadmap", "dev", **opts)
        self.assertEqual(len(self.store.read("A").events), 1)

    def test_shared(self):
        self.store.write(
            "A", "roadmap", "dev", rank=200, priority="P0", start="2028-02-01", field=["client=local-only"]
        )
        self.store.write("B", "roadmap", "dev", rank=100)

        def publish(flag):
            row = json.loads(
                self.command(
                    "share",
                    "--project",
                    "Personal",
                    "--folder",
                    str(self.root),
                    "--as",
                    "One",
                    "--json",
                    *flag,
                )
            )
            return team.read_file(Path(row["file"]))

        old = publish([])
        self.assertNotIn("roadmap", str(old))
        doc = publish(["--roadmap"])
        self.assertNotIn("local-only", str(doc))
        for plan in [{"fields": {}}, {"due": "invalid"}, {"rank": False}]:
            with self.assertRaises(Error):
                team.validate(dict(doc, issues=[dict(doc["issues"][0], roadmap=plan)]))
        other = Store(self.root / "other.db")
        self.addCleanup(other.db.close)
        other.write("Z", "plan", "dev", title="Other", refs=["dailies:work-a"])
        other.write("Z", "roadmap", "dev", priority="P2", due="2028-01-31")
        team.publish(other, self.root, ["Personal"], "Two", True)
        now = other.clock()
        docs, warnings = team.Folder(self.root).read(now)

        def board(snapshots):
            return team_view.dashboard(snapshots, warnings, now, {"sort": "roadmap"})["items"]

        items = board(docs)
        self.assertEqual(items, board(docs[::-1]))
        self.assertEqual([r["id"] for r in items], ["dailies:work-b", "dailies:work-a", "dailies:work-c"])
        self.assertEqual(items[1]["roadmap"], {"rank": 200})
        self.assertEqual(items[1]["problems"], ["Priority differs", "Start is after due date"])
        self.assertEqual(len(items[1]["records"]), 2)
        self.assertEqual(len(board([old, next(d for d in docs if d["owner"] == "Two")])), 3)
