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

    def test_audience_isolates_retries_history_and_revocation(self):
        east = ("--audience", "ops")
        west = ("--audience", "ops-west")
        self.assertNotIn("audience", self.create())
        self.assertEqual(self.create(*east)["audience"], "ops")
        self.assertIn("Audience ops", self.cli("writer", "status", "build", *east))
        self.assertEqual(self.create(*west)["audience"], "ops-west")
        a = self.call(*self.args, *east)
        b = self.call(*self.args, *west, "--revision", str(a["revision"]), text="Second")
        self.assertEqual(self.call(*self.args, *east), a)
        self.assertEqual((a["audience"], b["audience"]), ("ops", "ops-west"))
        self.assertEqual(
            [e["actor"] for e in self.store.read("A").events[-2:]],
            ["writer/ops/build", "writer/ops-west/build"],
        )
        for labels, expected in ((east, a), (west, b)):
            page = self.call("writer", "receipts", "build", *labels, "--request", "run-1")
            self.assertEqual(page["audience"], expected["audience"])
            self.assertEqual(page["items"], [dict(expected, state="recorded")])
        self.assertIn("Audience ops", self.cli("writer", "receipts", "build", *east))
        self.assertEqual(self.call("writer", "receipts", "build")["items"], [])
        self.assertEqual(self.call("writer", "revoke", "build", *east)["status"], "revoked")
        with self.assertRaisesRegex(Error, "inactive"):
            self.call(*self.args, *east)
        self.assertEqual(self.call("writer", "status", "build", *west)["status"], "active")
        self.assertEqual(self.status()["count"], 0)
        self.assertEqual(self.call("writer", "audiences")["items"], ["ops-west", "ops"])
        self.assertEqual(self.call("subscription", "audiences")["items"], [])

    def test_labelled_check_in_no_fallback_and_receipt_integrity(self):
        labels = ("--audience", "release")
        name = "check-in:daily"
        self.call("writer", "create", name, *self.scope, "--minutes", "1", *labels)
        args = ("writer", "note", name, *self.args[3:])
        for flags in ((), ("--audience", "other")):
            with self.assertRaisesRegex(Error, "scope mismatch"):
                self.call(*args, *flags)
        for invalid in ("a.b", "Ops", "-", "a" * 65):
            with self.assertRaisesRegex(Error, "one audience"):
                self.call("writer", "list", "--audience", invalid)
        with self.assertRaisesRegex(Error, "one audience"):
            self.call("writer", "revoke", name, *labels, *labels)
        self.assertIn("Audience release", self.cli(*args, *labels))
        self.assertTrue(self.store.read("A").events[-1]["check_in"])
        self.assertEqual(self.call("writer", "list")["items"], [])
        self.assertIn("Audience release", self.cli("writer", "list", *labels))
        page = self.call("writer", "list", *labels)
        self.assertEqual((page["audience"], page["items"][0]["name"]), ("release", name))
        with self.store.db as db:
            db.execute(
                "UPDATE metadata SET value=replace(value,'release','other') WHERE key=?",
                (writers.receipt_prefix(name, "release") + "run-1",),
            )
        with self.assertRaisesRegex(Error, "local history"):
            self.call(*args, *labels)
        for value in ("{", "[]", json.dumps(dict(name=name, audience="other"))):
            with self.store.db as db:
                db.execute(
                    "UPDATE metadata SET value=? WHERE key=?", (value, writers.grants("release") + name)
                )
            with self.assertRaisesRegex(Error, "local history"):
                self.call("writer", "list", *labels)

    def test_writer_directory_pagination(self):
        for i in range(51):
            writers.manage(
                self.store,
                "Sam",
                "create",
                "build",
                project="Shop",
                feature="A",
                minutes=1,
                audience=f"team{i:02}",
            )
        result = self.call("writer", "audiences")
        self.assertEqual(result["schema"], "dailies.writer-audiences.v1")
        self.assertEqual(len(result["items"]), 50)
        self.assertEqual(result["next_after"], "team49")
        self.assertIn("Continue with --after team49", self.cli("writer", "audiences"))
        self.assertIn("team50", self.cli("writer", "audiences", "--after", "team49"))

    def test_routine_writer_preserves_order_and_isolates_receipts(self):
        name = "check-in:daily"
        args = ("writer", "note", name, *self.args[3:])
        created = self.call("writer", "create", name, *self.scope, "--minutes", "10")
        self.assertTrue(created["check_in_only"])
        self.assertTrue(self.call("writer", "status", name)["check_in_only"])
        self.assertIn("Check-ins only", self.cli("writer", "list"))
        self.assertIn("Check-ins only", self.cli("writer", "status", name))
        for extra in [("--feature", "B"), ("--request", name), ("--revision", "2")]:
            with self.assertRaises(Error):
                self.call(*args, *extra)
        result = self.call(*args)
        self.assertEqual(result, self.call(*args, "--check-in"))
        self.assertTrue(self.store.read("A").events[-1]["check_in"])
        self.assertEqual([r["key"] for r in self.call("briefing")["changes"]], ["B", "A"])
        self.assertEqual([r["key"] for r in self.call("list")], ["B", "A"])
        regular = self.call("writer", "create", "check-in", *self.scope, "--minutes", "10")
        self.assertFalse(regular["check_in_only"])
        self.call("writer", "note", "check-in", *args[3:], "--revision", "3")
        self.assertEqual([r["key"] for r in self.call("briefing")["changes"]], ["A", "B"])
        for writer in (name, "check-in"):
            items = self.call("writer", "receipts", writer)["items"]
            self.assertEqual([item["name"] for item in items], [writer])
        self.cli("writer", "revoke", name)
        with self.assertRaisesRegex(Error, "inactive"):
            self.call(*args)
        for invalid in ("check-in:", "check-in:two:parts", "check-in:two.words"):
            with self.assertRaisesRegex(Error, "digits"):
                self.call("writer", "create", invalid, *self.scope, "--minutes", "1")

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

    def test_inspect_without_resubmission(self):
        audit = ("writer", "receipts", "build")
        with self.assertRaisesRegex(Error, "Unknown"):
            self.call(*audit)
        self.create()
        self.assertIn("No matching", self.cli(*audit))
        with self.assertRaisesRegex(Error, "non-negative"):
            self.cli(*audit, "--after", "-1")
        first = self.call(*self.args, text="Private handoff")
        self.call("writer", "create", "builder", *self.scope, "--minutes", "10")
        self.call(
            "writer",
            "note",
            "builder",
            *self.scope,
            "--request",
            "run-1",
            "--revision",
            "3",
            text="Some other update",
        )
        before = self.status()
        result = self.call(*audit, "--request", "run-1")
        self.assertEqual(result["schema"], "dailies.writer-receipts.v1")
        self.assertEqual(result["items"], [dict(first, state="recorded")])
        self.assertIsNone(result["next_after"])
        self.assertEqual(self.call(*audit, "--request", "absent")["items"], [])
        self.assertEqual(before, self.status())
        self.assertNotIn("Private", json.dumps(result))
        self.assertEqual(self.store.latest_sequence(), 4)
        self.cli("withdraw", "A", "--note", first["note"])
        self.call("writer", "revoke", "build")
        self.assertIn("withdrawn", self.cli(*audit))
        self.assertEqual(self.call(*audit)["status"], "revoked")
        with self.assertRaisesRegex(Error, "inactive"):
            self.call(*self.args)

    def test_receipt_pages(self):
        grant = self.create()
        self.store.clock = lambda: grant["created"] + self.store.latest_sequence() * 6
        for index in range(26):
            request = writers.Request("build", "Shop", "A", f"r{25 - index}", 1 if not index else index + 2)
            self.store.write(
                "A", "note", "writer/build", writer_request=request, detail="Progress", check_in=False
            )
        args = ("writer", "receipts", "build")
        first = self.call(*args)
        self.assertEqual(len(first["items"]), 25)
        self.assertEqual(first["next_after"], 27)
        self.assertIn("Continue with --after 27", self.cli(*args))
        second = self.call(*args, "--after", "27")
        self.assertIsNone(second["next_after"])
        self.assertEqual([r["revision"] for r in first["items"] + second["items"]], list(range(3, 29)))
        self.assertEqual(second["items"][0]["request"], "r0")

    def test_inconsistent_receipts(self):
        self.create()
        receipt = self.call(*self.args)
        db = self.store.db
        for changed in [
            dict(receipt, project="Other"),
            dict(receipt, previous=0),
            dict(receipt, request="new"),
            dict(receipt, detail="Private"),
            dict(receipt, revision=88),
            dict(receipt, revision=True),
            {},
            None,
        ]:
            with db:
                db.execute(
                    "UPDATE metadata SET value=? WHERE key='writer-receipt.v1:build:run-1'",
                    (json.dumps(changed),),
                )
            for args in [self.args, ("writer", "receipts", "build")]:
                with self.assertRaisesRegex(Error, "do not match"):
                    self.call(*args)
        with db:
            db.execute("DELETE FROM metadata WHERE key='writer-receipt.v1:build:run-1'")
        with self.assertRaisesRegex(Error, "do not match"):
            self.call("writer", "receipts", "build")
        with self.assertRaisesRegex(Error, "do not match"):
            self.call(*self.args, "--revision", "3")
        self.assertEqual(self.store.latest_sequence(), 3)
        self.assertEqual(self.call("writer", "revoke", "build")["status"], "revoked")

    def test_duplicate_revision_blocks_lookup_and_retry(self):
        start = self.create()["created"]
        with patch("dailies.storage.time.time", return_value=start + 1):
            first = self.call(*self.args)
        with patch("dailies.storage.time.time", return_value=start + 7):
            self.call(*self.args, "--request", "run-2", "--revision", "3", text="Another result")
        with self.store.db as db:
            db.execute(
                "UPDATE metadata SET value=? WHERE key='writer-receipt.v1:build:run-2'",
                (json.dumps(dict(first, request="run-2")),),
            )
        for args in [("writer", "receipts", "build"), self.args]:
            with self.assertRaisesRegex(Error, "do not match"):
                self.call(*args, "--request", "run-2")
        self.assertEqual(self.store.latest_sequence(), 4)
