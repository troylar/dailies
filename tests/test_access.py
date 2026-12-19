"""Atomic, explicit local offboarding across the reader and writer interfaces."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import access, cli, writers
from dailies.storage import Store
from dailies.tracker import Error


class Access(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "work.db"
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=str(self.root),
                DAILIES_DB=str(self.path),
                DAILIES_USER="Morgan",
                DAILIES_SESSION="",
                DAILIES_FEATURE="",
            )
        )
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.store.write("A", "plan", "Sam", project="Shop", title="Private title")
        self.label = ("--audience", "ops")
        self.select = ("revoke-access", *self.label, "--writer", "daily", "--subscription", "daily")
        self.scope = ("--project", "Shop", "--feature", "A")
        self.create(*self.label)

    def cli(self, *args):
        with redirect_stdout(io.StringIO()) as out, patch("sys.stdin", io.StringIO("Private detail")):
            cli.main(list(args))
        return out.getvalue()

    def call(self, *args):
        return json.loads(self.cli(*args, "--json"))

    def create(self, *label):
        for role, flags in (("writer", ()), ("subscription", ("--kind", "note"))):
            self.call(role, "create", "daily", *self.scope, "--minutes", "10", *label, *flags)

    def test_atomic_withdrawal_preserves_notes_and_other_groups(self):
        self.create()
        self.create("--audience", "ops-west")
        self.assertIn("Review only", self.cli(*self.select))
        before = self.call(*self.select)
        self.assertEqual(
            (before["schema"], before["status"], before["changes"]), (access.SCHEMA, "review", 2)
        )
        note = ("writer", "note", "daily", *self.scope, *self.label, "--request", "one", "--revision", "1")
        receipt = self.call(*note)
        with self.assertRaisesRegex(Error, "Review again"):
            self.call(*self.select, "--confirm", before["confirmation"])
        next_code = self.call(*self.select)["confirmation"]
        pending = self.call("subscription", "read", "daily", *self.label)
        with self.assertRaisesRegex(Error, "Review again"):
            self.call(*self.select, "--confirm", next_code)
        self.call("sharing", "pause")
        review = self.call(*self.select)
        self.assertEqual([x["pending"] for x in review["items"]], [True, False])
        self.assertIn("clears pending read", self.cli(*self.select))
        for private in ("Private", pending["receipt"], receipt["note"]):
            self.assertNotIn(private, json.dumps(review))
        applied = self.call(*self.select, "--confirm", review["confirmation"])
        self.assertEqual(
            (applied["status"], applied["changes"], applied["confirmation"]), ("revoked", 2, None)
        )
        self.assertEqual(applied["items"], review["items"])
        self.assertIn("Previously revoked 2", self.cli(*self.select))
        again = self.call(*self.select)
        self.assertEqual(again["status"], "already-revoked")
        self.assertFalse(any(x["pending"] for x in again["items"]))
        with self.assertRaisesRegex(Error, "Review again"):
            self.call(*self.select, "--confirm", review["confirmation"])
        self.assertEqual(
            self.call("writer", "receipts", "daily", *self.label)["items"][0]["note"], receipt["note"]
        )
        self.assertEqual(self.store.read("A").events[-1]["detail"], "Private detail")
        for role in ("writer", "subscription"):
            for flags in ((), ("--audience", "ops-west")):
                self.assertEqual(self.call(role, "status", "daily", *flags)["status"], "active")

    def test_matching_pending_page_is_revocable_while_paused(self):
        self.store.write("A", "note", "Sam", detail="Later")
        self.assertTrue(self.call("subscription", "read", "daily", *self.label)["receipt"])
        self.call("sharing", "pause")
        review = self.call(*self.select)
        self.assertEqual([x["pending"] for x in review["items"]], [True, False])
        applied = self.call(*self.select, "--confirm", review["confirmation"])
        self.assertEqual((applied["status"], applied["changes"]), ("revoked", 2))
        self.assertFalse(any(x["pending"] for x in self.call(*self.select)["items"]))

    def test_stale_pending_page_refuses_review_and_confirmation(self):
        db = self.store.db
        self.store.write("A", "note", "Sam", detail="Later")
        self.assertTrue(self.call("subscription", "read", "daily", *self.label)["receipt"])
        self.call("sharing", "pause")
        review = self.call(*self.select)
        self.assertEqual(review["status"], "review")
        grants = "SELECT key,value FROM metadata WHERE key LIKE 'writer.%' OR key LIKE 'subscription.%'"
        before = db.execute(grants).fetchall()
        with db:
            db.execute("DROP TRIGGER IF EXISTS events_immutable_update")
            db.execute("UPDATE events SET event=json_set(event,'$.at','2001-01-01T00:00:00+00:00')")
        for extra in ((), ("--confirm", review["confirmation"])):
            with self.assertRaisesRegex(Error, "Pending page changed"):
                self.call(*self.select, *extra)
        self.assertEqual(db.execute(grants).fetchall(), before)

    def test_selection_workspace_and_operator(self):
        code = self.call(*self.select)["confirmation"]
        for args in (
            self.select[:3],
            (*self.select, "--writer", "daily"),
            (*self.select, *self.label),
            (*self.select, "--subscription", "missing"),
            (*self.select, "--confirm", code, "--confirm", code),
            (*self.select[:-2], "--confirm", code),
        ):
            with self.assertRaises(Error):
                self.call(*args)
        copy = self.root / "copy.db"
        with closing(sqlite3.connect(copy)) as db:
            self.store.db.backup(db)
        for env in (
            dict(DAILIES_USER="Other"),
            dict(DAILIES_SESSION="run", DAILIES_FEATURE="A"),
            dict(DAILIES_DB=str(copy)),
            dict(DAILIES_USER="x" * 129),
        ):
            with patch.dict(os.environ, **env), self.assertRaises(Error):
                self.call(*self.select, "--confirm", code)
        self.assertEqual(self.call(*self.select)["confirmation"], code)
        for file in ("absent.db", "empty.vault"):
            with patch.dict(os.environ, DAILIES_DB=str(self.root / file)), self.assertRaises(Error):
                self.call(*self.select)
            self.assertFalse((self.root / file).exists())

    def test_corrupt_or_interrupted_grant_leaves_reads_intact(self):
        db = self.store.db
        code = self.call(*self.select)["confirmation"]
        with db:
            db.execute(
                "CREATE TRIGGER stop_update BEFORE UPDATE ON metadata WHEN NEW.key LIKE 'writer.%' BEGIN SELECT RAISE(IGNORE); END"
            )
        with self.assertRaisesRegex(Error, "No changes"):
            self.call(*self.select, "--confirm", code)
        self.assertEqual(self.call(*self.select)["confirmation"], code)
        db.execute("DROP TRIGGER stop_update")
        key = writers.grants("ops") + "daily"
        item = writers.load(db, "daily", "ops")
        del item["last"]
        for damaged in (item, dict(item, last=None, count=-1)):
            with db:
                db.execute("UPDATE metadata SET value=? WHERE key=?", (json.dumps(damaged), key))
            with self.assertRaisesRegex(Error, "Inconsistent"):
                self.call(*self.select)
        self.assertEqual(self.call("subscription", "status", "daily", *self.label)["status"], "active")

    def test_concurrent_confirmations(self):
        code = self.call(*self.select)["confirmation"]

        def revoke(_):
            store = Store(self.path)
            with closing(store.db):
                try:
                    return access.apply(
                        store,
                        "Morgan",
                        audiences=["ops"],
                        writer=["daily"],
                        subscription=["daily"],
                        confirm=[code],
                    )["status"]
                except Error as exc:
                    self.assertIn("Review again", str(exc))
                    return "stale"

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(revoke, range(2)), ["revoked", "stale"])

    def test_batch_limit_and_partial_prior_revocation(self):
        flags = ["--writer", "daily"]
        for n in range(50):
            name = f"job{n}"
            writers.manage(
                self.store, "Morgan", "create", name, project="Shop", feature="A", minutes=5, audience="ops"
            )
            flags.extend(["--writer", name])
        with self.assertRaisesRegex(Error, "distinct"):
            self.call("revoke-access", *self.label, *flags)
        self.call("writer", "revoke", "daily", *self.label)
        args = ("revoke-access", *self.label, *flags[:-2])
        review = self.call(*args)
        self.assertEqual(review["changes"], 49)
        result = self.call(*args, "--confirm", review["confirmation"])
        self.assertEqual(result["changes"], 49)
        self.assertEqual(self.call("writer", "status", "job49", *self.label)["status"], "active")
