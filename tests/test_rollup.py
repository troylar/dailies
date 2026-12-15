"""The CLI and web watchlists count the same leaves, including partial estimates."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, rollup, web
from dailies.storage import Store
from dailies.tracker import Error


class Rollups(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "case.db"
        self.enterContext(
            patch.dict(
                os.environ, DAILIES_DB=str(self.path), HOME=str(self.path.parent), DAILIES_SESSION=""
            )
        )
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        for key in "ABCDE":
            self.store.write(
                key, "plan", "Riley", title=f"Issue {key}", project="One" if key == "A" else "Two", now=100
            )
            for num in range(1, 5):
                start = 100 + 100 * num
                self.store.write(key, "add", "Riley", name=f"Task {num}", now=start)
                if num < 4:
                    self.store.write(key, "start", "Riley", id=num, now=start + 1)
                    self.store.write(key, "done", "Riley", id=num, now=start + 61)

    def run_cli(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(["rollup", *args])
        return out.getvalue()

    def test_many(self):
        self.assertIn("75%", self.run_cli(*"ABCDE"))
        d = json.loads(self.run_cli(*"ABCDEA", "--json"))
        self.assertEqual((d["done"], d["total"], d["issues"]), (15, 20, 5))
        self.assertEqual(d["serial"], [300] * 3)
        self.assertEqual(d["parallel"], [60] * 3)
        url = "view=briefing&project=One" + "".join("&watch=" + k for k in "ABCDEA")
        brief = web.view(self.path, url, None, False)[2]["briefing"]
        self.assertEqual(brief["watch"], d)
        self.assertEqual(brief["overall"]["total"], 4)
        with self.assertRaisesRegex(Error, "25"):
            rollup.watch(self.store, range(26), 1000)

    def test_incomplete(self):
        self.store.write("Z", "plan", "Riley", title="Unplanned")
        self.store.write("A", "wait", "Riley", id=4, detail="Approval")
        self.assertIn("Missing issue", self.run_cli("A", "B", "missing"))
        for key in ("A", "Z", "missing"):
            group = json.loads(self.run_cli(key, "B", "--json"))
            self.assertIsNone(group["serial"])
            self.assertEqual(group["estimated"], 1)
        self.assertIn("No combined forecast", self.run_cli("Z"))
        self.assertIn("Resolve the blocker", self.run_cli("A"))
        self.store.write("B", "done", "Riley", id=4)
        self.assertIn("All planned tasks complete", self.run_cli("B"))
        self.store.write("Z", "add", "Riley", name="First")
        self.assertIn("three timed completions", self.run_cli("Z"))
