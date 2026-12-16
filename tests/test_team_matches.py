"""Receiver-only selections use current evidence, never stored task counts."""

import io
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from importlib.util import find_spec
from threading import Barrier
from unittest.mock import patch

from dailies import cli, recovery, team, team_batches, team_checkpoints, team_matches, vault
from dailies.storage import Store
from dailies.tracker import Error
from tests import test_team_batches


@unittest.skipUnless(find_spec("sqlcipher3"), "Requires SQLCipher")
class Matches(unittest.TestCase):
    def setUp(self):
        b = self.b = test_team_batches.Batches()
        self.addCleanup(b.doCleanups)
        b.setUp()
        self.w = b.root / "received.vault"
        self.grant = b.root / "grant.yaml"
        self.grant.write_text(json.dumps(b.grant))
        ring = self.enterContext(patch.object(vault, "backend")).return_value
        keys = {}
        ring.get_password.side_effect = lambda service, name: keys.get(name)
        ring.set_password.side_effect = lambda service, name, value: keys.update({name: value})
        self.enterContext(patch.dict(os.environ, DAILIES_DB=str(self.w)))
        with redirect_stdout(io.StringIO()):
            vault.create(self.w)
        self.store = Store(self.w)
        self.addCleanup(self.store.db.close)
        self.store.write("WEB-1", "plan", "Riley", title="Checkout", project="App", refs=[])
        self.requirement()
        self.accept(b.one)

    def requirement(self):
        self.store.write("WEB-1", "depends", "Riley", add="demo/api#42", condition="Confirm contract")

    def accept(self, doc):
        b = self.b
        team_batches.receive(self.store.db, b.grant, b.receiver, b.seal(doc))

    def query(self, operation="show", issue="P-9", *, text=False, ref="demo/api#42", stream=None):
        args = ["team-dependency", operation, "WEB-1", ref]
        if operation != "show":
            args.extend([stream or self.b.grant["stream"], issue])
        args.extend(["--grant", str(self.grant), "--recipient-key", str(self.b.private)])
        with redirect_stdout(io.StringIO()) as out:
            cli.main(args if text else [*args, "--json"])
        return out.getvalue() if text else json.loads(out.getvalue())

    def test_follow(self):
        db = self.store.db
        baseline = db.execute("SELECT * FROM events").fetchall()
        with self.assertRaisesRegex(Error, "No saved"):
            self.query()
        self.assertFalse(team_matches.exists(db))
        with self.assertRaisesRegex(Error, "Receive the selected"):
            self.query("save", "MISSING")
        self.assertIn("Match saved", self.query("save", text=True))
        saved = self.query("save")
        self.assertEqual(saved["association"], "saved")
        self.assertEqual(saved["schema"], "dailies.team-match.v1")
        self.assertEqual(saved["observation"]["done"], 1)
        self.accept(self.b.two)
        self.accept(self.b.two)
        updated = self.query(ref="https://github.com/Demo/API/issues/42")
        self.assertEqual(updated["observation"]["done"], 2)
        self.assertIn("Saved match", self.query(text=True))
        rows = db.execute("SELECT * FROM progress_matches").fetchall()
        self.assertEqual(len(rows), 1)
        for private in ("WEB-1", "demo/api", "Confirm contract", str(self.b.private)):
            self.assertNotIn(private, str(rows))
        self.accept(self.b.batch(3, self.b.two, key="P-8"))
        with self.assertRaisesRegex(Error, "different issue"):
            self.query("save", "P-8")
        with self.assertRaisesRegex(Error, "exact saved"):
            self.query("forget", "P-8")
        self.assertEqual(self.query()["key"], "P-9")
        self.assertIn("Match forgotten", self.query("forget", text=True))
        with self.assertRaisesRegex(Error, "No saved"):
            self.query()
        self.assertEqual(self.query("save", "P-8")["key"], "P-8")
        self.assertEqual(db.execute("SELECT * FROM events").fetchall(), baseline)

    def test_invalid_grant(self):
        self.grant.write_bytes(b"\xffinvalid")
        with self.assertRaisesRegex(Error, "Cannot read the grant"):
            self.query("save")
        self.assertFalse(team_matches.exists(self.store.db))

    def test_revision(self):
        self.query("save")
        self.store.write("WEB-1", "depends", "Riley", remove="demo/api#42")
        review = dict(
            schema="dailies.team-match.v1", status="review", stream=self.b.grant["stream"], key="P-9"
        )
        self.assertEqual(self.query(), review)
        with self.assertRaisesRegex(Error, "qualified dependency"):
            self.query("save")
        self.requirement()
        self.assertEqual(self.query(), review)
        self.assertIn("Dependencies changed", self.query(text=True))
        self.assertEqual(
            self.query("forget", review["key"], stream=review["stream"])["status"], "forgotten"
        )
        self.query("save")
        self.assertEqual(self.query()["condition"], "Confirm contract")
        with self.store.db:
            self.store.db.execute("UPDATE progress_matches SET issue='P-8'")
        with self.assertRaisesRegex(Error, "Saved match inconsistent"):
            self.query()

    def test_withheld(self):
        self.query("save")
        self.accept(self.b.three)
        self.assertEqual(self.query(), dict(schema=team_matches.SCHEMA, status="gap", batch=2))
        self.assertIn("Review batch 2", self.query(text=True))
        with self.assertRaisesRegex(Error, "withheld"):
            self.query("save")
        self.accept(self.b.two)
        self.assertEqual(self.query()["observation"]["done"], 3)
        self.accept(self.b.batch(3, self.b.two, done=0))
        self.assertEqual(self.query()["status"], "conflict")
        args = (self.w, "pilot", self.b.grant["public_key"])
        token = team_checkpoints.retire(*args, None)["confirmation"]
        team_checkpoints.retire(*args, token)
        self.assertEqual(self.query(), dict(schema=team_matches.SCHEMA, status="retired"))
        self.assertEqual(self.query("forget")["status"], "forgotten")

    def test_recovery_and_epoch(self):
        self.query("save")
        backup = self.b.root / "copy.backup.vault"
        restored = self.b.root / "restored.vault"
        recovery.snapshot(self.w, backup)
        recovery.snapshot(backup, restored, restore=True)
        with patch.dict(os.environ, DAILIES_DB=str(restored)), self.assertRaisesRegex(Error, "No saved"):
            self.query()
        self.assertEqual(self.query()["key"], "P-9")
        new = dict(self.b.grant, epoch=2, enabled=False)
        team_batches.receive(self.store.db, new, self.b.receiver)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM progress_matches").fetchone()[0], 0)
        with self.assertRaisesRegex(Error, "No saved"):
            self.query()

    def test_competing_selections(self):
        self.accept(self.b.batch(2, self.b.one, key="P-8"))
        ready = Barrier(2, timeout=10)

        def save(key):
            ready.wait()
            try:
                return team_matches.command(
                    self.w,
                    "save",
                    "WEB-1",
                    "demo/api#42",
                    str(self.grant),
                    str(self.b.private),
                    self.b.grant["stream"],
                    key,
                )["key"]
            except Error as exc:
                self.assertIn("different issue", str(exc))
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save, ["P-8", "P-9"]))
        self.assertEqual(results.count(None), 1)
        self.assertIn(self.query()["key"], results)

    def test_atomic(self):
        raw = self.grant.read_bytes()
        with (
            patch.object(team, "read_regular", side_effect=[raw, b"changed"]),
            self.assertRaisesRegex(Error, "Grant changed"),
        ):
            self.query("save")
        self.assertFalse(team_matches.exists(self.store.db))
        with self.assertRaisesRegex(Error, "expected publisher"):
            self.query("save", stream="wrong")
        with self.assertRaisesRegex(Error, "qualified"):
            self.query("save", ref="WEB-1")
        self.query("save")
        with (
            patch.object(team, "read_regular", side_effect=[raw, b"changed"]),
            self.assertRaisesRegex(Error, "Grant changed"),
        ):
            self.query("forget")
        self.assertEqual(self.query()["key"], "P-9")
