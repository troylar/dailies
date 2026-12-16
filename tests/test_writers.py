"""Local writer contract on disposable workspaces, including retries after interruption."""

import io
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, writers
from dailies.storage import Store
from dailies.tracker import Error


class Writers(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.home / "work.db"
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=str(self.home),
                DAILIES_DB=str(self.path),
                DAILIES_USER="Sam",
                DAILIES_FEATURE="",
                DAILIES_SESSION="",
            )
        )
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.store.write("A", "plan", "Sam", project="Shop", title="Private")
        self.store.write("B", "plan", "Sam", project="Shop", title="Other")
        self.scope = ("--project", "Shop", "--feature", "A")
        self.args = ("writer", "note", "build", *self.scope, "--revision", "1", "--request", "run-1")

    def cli(self, *args, text="Ready"):
        with redirect_stdout(io.StringIO()) as output, patch("sys.stdin", io.StringIO(text)):
            cli.main(list(args))
        return output.getvalue()

    def call(self, *args, **kw):
        return json.loads(self.cli(*args, "--json", **kw))

    def create(self, *extra):
        return self.call("writer", "create", "build", *self.scope, "--minutes", "10", *extra)

    def status(self):
        return self.call("writer", "status", "build")

    def test_list(self):
        self.assertEqual(self.call("writer", "list")["items"], [])
        for i in range(51):
            writers.manage(
                self.store, "Sam", "create", f"job{i:02d}", project="Shop", feature="A", minutes=10
            )
        page = self.call("writer", "list")
        self.assertTrue(page["more"])
        self.assertEqual(len(page["items"]), 50)
        self.assertIn("Continue with --after job49", self.cli("writer", "list"))
        self.assertIn("job50", self.cli("writer", "list", "--after", "job49"))

    def test_retry_and_withdrawal(self):
        self.assertEqual(self.create()["revision"], 1)
        self.assertIn("active", self.cli("writer", "status", "build"))
        r = self.call(*self.args, "--check-in", text="Ready\n")
        self.assertEqual(r["schema"], "dailies.writer.v1")
        self.assertEqual(r["revision"], 3)
        self.assertNotIn("Ready", json.dumps(r))
        self.assertIn(r["note"], self.cli(*self.args, "--check-in"))
        note = self.store.read("A").events[-1]
        self.assertEqual(
            (note["origin"], note["actor"], note["check_in"]), ("Local writer", "writer/build", True)
        )
        self.store.write("A", "note", "Sam", detail="Another change")
        self.assertEqual(r, self.call(*self.args, "--check-in"))
        for extra in [(), ("--check-in", "--revision", "3")]:
            with self.assertRaisesRegex(Error, "already used"):
                self.call(*self.args, *extra)
        self.assertEqual(self.status()["count"], 1)
        self.cli("withdraw", "A", "--note", r["note"])
        with self.assertRaisesRegex(Error, "withdrawn"):
            self.call(*self.args, "--check-in")
        self.assertNotIn("Ready", str(self.store.db.execute("SELECT * FROM metadata").fetchall()))

    def test_boundaries(self):
        with self.assertRaisesRegex(Error, "Unknown"):
            self.status()
        with self.assertRaisesRegex(Error, "lifetime"):
            self.create("--minutes", "0")
        with self.assertRaisesRegex(Error, "existing"):
            self.create("--project", "Wrong")
        self.create()
        with self.assertRaisesRegex(Error, "already used"):
            self.create()
        with (
            patch.dict(os.environ, DAILIES_FEATURE="A", DAILIES_SESSION="busy"),
            self.assertRaisesRegex(Error, "bound"),
        ):
            self.cli("writer", "revoke", "build")
        for text in ["", "  ", "two\nlines", "x" * 2001, "password=synthetic"]:
            with self.assertRaises(Error):
                self.call(*self.args, text=text)
        for extra in [
            ("--feature", "B"),
            ("--project", "Wrong"),
            ("--revision", "0"),
            ("--request", "not valid"),
        ]:
            with self.assertRaises(Error):
                self.call(*self.args, *extra)
        self.assertEqual(self.status()["count"], 0)
        self.call(*self.args)
        with self.assertRaisesRegex(Error, "used"):
            self.call(*self.args, text="Different")
        with self.assertRaisesRegex(Error, "five seconds"):
            self.call(*self.args, "--request", "run-2", "--revision", "3")
        with patch.object(writers, "MAX_NOTES", 1):
            self.assertEqual(self.status()["status"], "exhausted")
            self.call(*self.args)
            with self.assertRaisesRegex(Error, "exhausted"):
                self.call(*self.args, "--request", "run-2", "--revision", "3")
        with patch("dailies.storage.time.time", return_value=self.status()["expires"]):
            with self.assertRaisesRegex(Error, "inactive"):
                self.call(*self.args)
        self.assertEqual(self.store.latest_sequence(), 3)

    def test_scope_and_revision_come_from_events(self):
        db = self.store.db
        with db:
            db.execute("UPDATE summaries SET project='Other' WHERE feature='A'")
        with self.assertRaisesRegex(Error, "existing"):
            self.create("--project", "Other")
        self.create()
        self.store.write("A", "note", "Sam", detail="Ahead")
        with db:
            db.execute("UPDATE summaries SET revision=1 WHERE feature='A'")
        self.assertEqual(self.status()["revision"], 3)
        with self.assertRaisesRegex(Error, "changed"):
            self.call(*self.args)
        with db:
            db.execute("DELETE FROM summaries WHERE feature='A'")
        self.assertEqual(self.call("writer", "revoke", "build")["status"], "revoked")
        self.assertEqual(self.status()["status"], "revoked")

    def test_missing_history_does_not_prevent_revocation(self):
        self.create()
        with self.store.db as db:
            db.execute("DELETE FROM events WHERE feature='A'")
        self.assertEqual(self.status()["status"], "unavailable")
        self.assertIsNone(self.status()["revision"])
        self.assertEqual(self.call("writer", "revoke", "build")["status"], "revoked")

    def test_restore_and_revoke(self):
        self.create()
        ref = self.call("sharing", "pause")["reference"]
        with self.assertRaisesRegex(Error, "paused"):
            self.call(*self.args)
        self.cli("sharing", "resume", ref)
        snapshot = self.home / "copy.db"
        self.cli("backup", str(snapshot))
        first = self.call("writer", "revoke", "build")
        self.assertEqual(first, self.call("writer", "revoke", "build"))
        with self.assertRaisesRegex(Error, "inactive"):
            self.call(*self.args)
        with patch.dict(os.environ, DAILIES_DB=str(self.home / "restored.db")):
            self.cli("restore", str(snapshot))
            self.cli("sharing", "resume", self.call("sharing", "status")["pauses"][0]["id"])
            self.assertEqual(self.status()["status"], "restored")
            with self.assertRaisesRegex(Error, "inactive"):
                self.call(*self.args)

    def test_atomic_concurrent_retry(self):
        self.create()
        with (
            patch.object(writers.Request, "record", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            self.call(*self.args)
        self.assertEqual(self.status()["count"], 0)
        self.assertEqual(self.store.latest_sequence(), 2)

        def post(_):
            store = Store(self.path)
            with closing(store.db):
                request = writers.Request("build", "Shop", "A", "retry", 1)
                return store.write(
                    "A", "note", "writer/build", writer_request=request, detail="Done", check_in=False
                )

        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(post, range(8)))
        self.assertTrue(all(value == results[0] for value in results))
        self.assertEqual(self.store.latest_sequence(), 3)
        self.assertEqual(self.status()["count"], 1)
