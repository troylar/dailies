"""B01: compare the schema 6 event log and public projections across recovery."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, web


class RecoveryBaseline(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder)
        self.now = 1_800_000_000

    def run_cli(self, path, *args):
        with (
            patch.dict(os.environ, {"DAILIES_DB": str(path), "DAILIES_USER": "Sam"}, clear=True),
            patch("dailies.storage.time.time", return_value=self.now),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(cli.main([*args, "--json"]) or 0, 0, args)
        return json.loads(output.getvalue())

    def capture(self, path):
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (6,))
            events = db.execute("SELECT seq, feature, event FROM events ORDER BY seq").fetchall()
        return events, self.run_cli(path, "list"), self.run_cli(path, "show", "WEB-52")

    def test_local_ids_survive_updates_and_isolate_identical_keys(self):
        identities = set()
        with patch("dailies.updates.urlopen") as network:
            for name in ("first", "second"):
                path = self.root / f"{name}.db"
                self.run_cli(path, "plan", "WEB-52", name, "--project", "Shop")
                self.run_cli(path, "add", "WEB-52", "Verify contract")
                first = self.run_cli(path, "show", "WEB-52")
                self.run_cli(path, "add", "WEB-52", "Check receipt")
                self.run_cli(path, "start", "WEB-52", "1")
                updated = self.run_cli(path, "show", "WEB-52")
                issue = web.view(path, "view=work&key=WEB-52", None, False)[2]["issue"]
                self.assertEqual(issue["title"], name)
                for field in ("workspace_id", "issue_id"):
                    self.assertEqual(first[field], updated[field])
                    self.assertEqual(issue[field], updated[field])
                    identities.add(issue[field])
                tasks = {t["id"]: t["task_id"] for t in issue["tasks"]}
                self.assertEqual(tasks, {t["id"]: t["task_id"] for t in updated["tasks"]})
                self.assertEqual(first["tasks"][0]["task_id"], tasks[1])
                identities.update(tasks.values())
                self.run_cli(path, "plan", "WEB-53", "Second issue", "--project", "Shop")
                other = self.run_cli(path, "show", "WEB-53")
                self.assertEqual(other["workspace_id"], issue["workspace_id"])
                identities.add(other["issue_id"])
            network.assert_not_called()
        self.assertEqual(len(identities), 10)

    def test_rebuild_matches_original_and_preserves_source(self):
        source = self.root / "original.db"
        backup = self.root / "snapshot.db"
        restored = self.root / "restored.db"
        self.run_cli(source, "plan", "WEB-52", "Checkout", "--project", "Shop", "--ref", "shop/ui#52")
        self.run_cli(source, "add", "WEB-52", "Verify contract")
        self.run_cli(source, "link", "WEB-52", "shop/ui#71", "--task", "1", "--kind", "pr")
        self.run_cli(source, "--origin", "Codex", "start", "WEB-52", "1")
        self.now += 37
        self.run_cli(source, "wait", "WEB-52", "1", "Confirm currency", "--on", "Sam")
        self.now += 90

        original = self.capture(source)
        issue = original[2]
        self.assertEqual(issue["times"]["active"], 37)
        self.assertEqual(issue["times"]["wait_only"], 90)
        self.assertEqual(issue["refs"], ["shop/ui#52"])
        self.assertEqual(issue["tasks"][0]["links"][0]["url"], "https://github.com/shop/ui/pull/71")

        self.run_cli(source, "backup", str(backup))
        self.assertEqual(self.capture(backup), original)
        # Force reconstruction from events rather than a copied projection.
        with closing(sqlite3.connect(backup)) as db, db:
            self.assertEqual(db.execute("DELETE FROM summaries").rowcount, 1)
        self.run_cli(restored, "restore", str(backup))
        self.assertEqual(self.capture(restored), original)
        self.assertEqual(self.capture(source), original)
