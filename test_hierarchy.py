"""Verify nested issue totals, failed links and schema upgrades."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, hierarchy, web
from dailies.recovery import snapshot
from dailies.storage import Store
from dailies.tracker import Error


class HierarchyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "work.db"
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        for key, project, refs in (
            ("ROOT", "Portal", ["https://jira.example.org/browse/PORTAL-110"]),
            ("AUTH", "Portal", []),
            ("SEC", "Security", ["https://github.com/example/auth/issues/9"]),
            ("DOC", "Docs", []),
        ):
            self.store.write(key, "plan", "Riley", title=key.title(), project=project, refs=refs)
            self.store.write(key, "add", "Riley", name="One task")

    def invoke(self, *args):
        with (
            patch.dict(os.environ, {"DAILIES_DB": str(self.path)}),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(cli.main(["hierarchy", *args]), 0)
        return output.getvalue()

    def test_nested_cross_project_work_and_reparenting(self):
        self.invoke("AUTH", "--under", "ROOT")
        self.invoke("SEC", "--under", "AUTH")
        self.invoke("DOC", "--under", "ROOT")
        self.store.write("SEC", "done", "Riley", id=1)
        result = json.loads(self.invoke("ROOT", "--limit", "1", "--json"))
        self.assertEqual((result["done"], result["total"], result["descendants"]), (1, 4, 3))
        self.assertEqual(result["child_count"], 2)
        self.assertTrue(result["children"][0]["has_children"])
        self.assertEqual((result["children"][0]["done"], result["children"][0]["total"]), (1, 2))
        self.assertEqual(result["refs"], ["https://jira.example.org/browse/PORTAL-110"])
        self.assertEqual(hierarchy.read(self.store, "SEC")["parent"]["key"], "AUTH")
        self.assertIn("Parent ROOT", self.invoke("AUTH"))
        self.assertIn("(contains work)", self.invoke("ROOT"))
        self.assertEqual(
            json.loads(self.invoke("ROOT", "--offset", "1", "--json"))["children"][0]["key"], "DOC"
        )
        info = web.view(self.path, "key=ROOT&hierarchyOffset=1", None, False)[2]["issue"]
        self.assertEqual(info["hierarchy"]["children"][0]["key"], "DOC")
        self.invoke("SEC", "--under", "DOC")
        self.assertEqual(hierarchy.read(self.store, "AUTH")["done"], 0)
        self.assertEqual(hierarchy.read(self.store, "ROOT")["done"], 1)
        self.invoke("DOC", "--detach")
        self.assertEqual(hierarchy.read(self.store, "ROOT")["total"], 2)
        self.assertEqual(hierarchy.read(self.store, "DOC")["total"], 2)
        self.assertEqual(self.store.read("SEC").parent, "DOC")

    def test_reject_cycles_and_missing_records(self):
        self.invoke("AUTH", "--under", "ROOT")
        self.invoke("SEC", "--under", "AUTH")
        sequence = self.store.latest_sequence()
        for args, error in (
            (("ROOT", "--under", "SEC"), "cycle"),
            (("ROOT", "--under", "ROOT"), "cycle"),
            (("DOC", "--under", "UNKNOWN"), "Unknown parent"),
            (("AUTH", "--under", "ROOT"), "already set"),
            (("DOC", "--detach"), "already set"),
            (("UNKNOWN",), "Unknown feature"),
            (("DOC", "--limit", "0"), "valid offset"),
        ):
            with self.subTest(args=args), self.assertRaisesRegex(Error, error):
                self.invoke(*args)
        with self.assertRaisesRegex(Error, "valid offset"):
            hierarchy.read(self.store, "DOC", offset=-1)
        self.assertEqual(self.store.latest_sequence(), sequence)

    def test_schema_5_upgrade_preserves_existing_records_and_restore_rebuilds_rollup(self):
        with self.store.db:
            self.store.db.execute("DROP INDEX by_parent")
            self.store.db.execute("PRAGMA user_version=5")
        with self.assertRaisesRegex(Error, "Database version differs"):
            Store(self.path, read_only=True)
        with closing(Store(self.path).db) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 6)
            self.assertIsNotNone(
                db.execute("SELECT name FROM sqlite_master WHERE name='by_parent'").fetchone()
            )
        self.invoke("DOC", "--under", "ROOT")
        restored = self.path.with_name("restored.db")
        # Reconstruct the parent projection from the original event stream.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE summaries SET body=json_remove(body, '$.parent') WHERE feature='DOC'")
        snapshot(self.path, restored, restore=True)
        reader = Store(restored, read_only=True)
        with closing(reader.db):
            self.assertEqual(hierarchy.read(reader, "DOC")["parent"]["key"], "ROOT")
