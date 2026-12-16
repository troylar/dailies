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

    def overview(self, *keys, text=False, now=1780000010):
        args = [
            "team-dependency",
            "overview",
            *keys,
            "--grant",
            str(self.grant),
            "--recipient-key",
            str(self.b.private),
        ]
        with patch("time.time", return_value=now), redirect_stdout(io.StringIO()) as out:
            cli.main(args if text else [*args, "--json"])
        return out.getvalue() if text else json.loads(out.getvalue())

    def another(self, issue="P-9", ref="demo/api#42"):
        self.store.write("WEB-2", "plan", "Riley", title="Web", project="App", refs=[])
        self.store.write("WEB-2", "depends", "Riley", add=ref, condition="Check service")
        team_matches.command(
            self.w,
            "save",
            "WEB-2",
            ref,
            str(self.grant),
            str(self.b.private),
            self.b.grant["stream"],
            issue,
        )

    def test_overview_shared(self):
        self.query("save")
        self.another()
        self.accept(self.b.two)
        self.accept(self.b.two)
        db = self.store.db
        baseline = db.execute("SELECT * FROM events").fetchall()
        result = self.overview("WEB-1", "WEB-2", "WEB-1")
        self.assertEqual(result["schema"], "dailies.team-overview.v1")
        self.assertEqual(result["selected"], ["WEB-1", "WEB-2"])
        self.assertEqual(
            result["counts"],
            dict(selected=2, requirements=2, upstream=1, fresh=1, done=2, total=10, left=8),
        )
        (group,) = result["groups"]
        self.assertEqual(group["key"], "P-9")
        self.assertEqual(
            [r["condition"] for r in group["requirements"]], ["Confirm contract", "Check service"]
        )
        self.assertEqual(group["observation"], self.query()["observation"])
        plain = self.overview("WEB-1", "WEB-2", text=True)
        self.assertEqual(plain.count("P-9"), 1)
        self.assertIn("2/10 tasks complete", plain)
        self.assertIn("Delivery unknown", plain)
        self.assertNotIn("WEB-2", str(self.overview("WEB-1")))
        self.assertEqual(db.execute("SELECT * FROM events").fetchall(), baseline)

    def test_overview_incomplete(self):
        self.store.write("WEB-2", "plan", "Riley", title="Second", project="App", refs=[])
        self.store.write("WEB-1", "depends", "Riley", add="local:WEB-2", condition="Review locally")
        result = self.overview("WEB-1", "WEB-2")
        self.assertEqual(result["empty"], ["WEB-2"])
        self.assertEqual({r["status"] for r in result["separate"]}, {"local", "unmatched"})
        self.assertEqual(result["groups"], [])
        self.assertIn("No dependencies", self.overview("WEB-1", "WEB-2", text=True))
        self.assertFalse(team_matches.exists(self.store.db))
        self.query("save")
        self.store.write("WEB-1", "depends", "Riley", remove="local:WEB-2")
        result = self.overview("WEB-1")
        self.assertEqual(result["separate"][0]["status"], "review")
        self.assertNotIn("P-9", str(result))
        with self.assertRaisesRegex(Error, "Unknown local"):
            self.overview("WEB-1", "BAD")
        with self.assertRaisesRegex(Error, "50 distinct"):
            self.overview(*map(str, range(51)))

    def test_overview_disputed(self):
        self.query("save")
        self.accept(self.b.batch(2, self.b.one, key="P-8"))
        self.another(issue="P-8")
        result = self.overview("WEB-1", "WEB-2")
        self.assertEqual([r["status"] for r in result["groups"]], ["disputed", "disputed"])
        plain = self.overview("WEB-1", "WEB-2", text=True)
        self.assertEqual(plain.count("Disputed"), 2)
        self.assertNotIn("tasks complete", plain)
        self.assertNotIn("observation", str(result))
        self.assertEqual(result["counts"]["total"], 0)
        self.assertEqual(self.overview("WEB-1")["counts"]["done"], 1)

    def test_overview_age(self):
        self.query("save")
        self.accept(self.b.batch(2, self.b.one, key="P-8", done=0, total=0))
        self.another("P-8", "demo/api#43")
        result = self.overview("WEB-1", "WEB-2")
        self.assertEqual([r["status"] for r in result["groups"]], ["unplanned", "reported"])
        self.assertEqual(result["counts"]["fresh"], 1)
        self.assertIn("No planned tasks", self.overview("WEB-1", "WEB-2", text=True))
        for delta, status in ((-1, "future"), (team.STALE + 1, "stale")):
            result = self.overview("WEB-1", now=1780000000 + delta)
            self.assertEqual(result["groups"][0]["status"], status)
            self.assertEqual(result["counts"]["fresh"], 0)
            self.assertEqual(result["counts"]["total"], 0)

    def test_overview_withheld(self):
        self.query("save")
        raw = self.grant.read_bytes()
        with (
            patch.object(team, "read_regular", side_effect=[raw, b"changed"]),
            self.assertRaisesRegex(Error, "Grant changed"),
        ):
            self.overview("WEB-1")
        self.accept(self.b.three)
        schema = "dailies.team-overview.v1"
        self.assertEqual(self.overview("WEB-1"), dict(schema=schema, status="gap", batch=2))
        self.assertIn("Progress withheld", self.overview("WEB-1", text=True))
        self.accept(self.b.two)
        self.assertEqual(self.overview("WEB-1")["counts"]["done"], 3)
        self.assertEqual(self.overview("WEB-1", now=2000000001), dict(schema=schema, status="suspended"))
        self.accept(self.b.batch(3, self.b.two, done=0))
        self.assertEqual(self.overview("WEB-1"), dict(schema=schema, status="conflict", batch=3))
        args = (self.w, "pilot", self.b.grant["public_key"])
        token = team_checkpoints.retire(*args, None)["confirmation"]
        team_checkpoints.retire(*args, token)
        self.assertEqual(self.overview("WEB-1"), dict(schema=schema, status="retired"))

    def test_overview_inconsistent(self):
        self.query("save")
        with self.store.db:
            self.store.db.execute("UPDATE progress_matches SET issue='P-8'")
        with self.assertRaisesRegex(Error, "Saved match inconsistent"):
            self.overview("WEB-1")

    def test_overview_bounded(self):
        self.query("save")
        db = self.store.db
        scope = team_batches.contract(self.b.grant)
        identity = team.digest(self.b.grant)
        with db:
            db.executemany("INSERT INTO events(feature,event) VALUES ('WEB-1','{}')", [()] * 10000)
            db.executemany(
                "INSERT INTO progress_events VALUES(?,?,1,?)",
                ((scope, i, json.dumps({"key": f"other-{i}"})) for i in range(2, 10002)),
            )
            db.executemany(
                "INSERT INTO progress_matches VALUES(?,?,?,'unknown','','')",
                ((scope, identity, str(i)) for i in range(10000)),
            )

        # A scan of any unrelated history or mapping exceeds this instruction budget.
        def inspect(path, grant, recipient, reader):
            db.set_progress_handler(lambda: 1, 5000)
            try:
                return reader(db, self.b.grant, self.b.receiver[2])
            finally:
                db.set_progress_handler(None, 0)

        with patch("dailies.team_progress.receiver", side_effect=inspect):
            self.assertEqual(self.overview("WEB-1")["counts"]["done"], 1)
        with db:
            db.execute("DROP INDEX progress_by_issue")
        with self.assertRaisesRegex(Error, "team-receive"):
            self.overview("WEB-1")

    def test_overview_missing_evidence(self):
        self.query("save")
        with self.store.db:
            self.store.db.execute("DELETE FROM progress_events")
        result = self.overview("WEB-1")
        self.assertEqual(result["groups"][0]["status"], "missing")
        self.assertEqual(result["counts"]["fresh"], 0)

    def test_overview_requires_original_plan(self):
        self.query("save")
        self.another()
        db = self.store.db
        with db:
            db.execute(
                "UPDATE events SET event=json_set(event,'$.key','OTHER') WHERE feature='WEB-2' AND json_extract(event,'$.kind')='plan'"
            )
        with self.assertRaisesRegex(Error, "missing plan"):
            self.overview("WEB-1", "WEB-2")
        with db:
            db.execute("DELETE FROM events WHERE feature='WEB-2' AND json_extract(event,'$.kind')='plan'")
        with self.assertRaisesRegex(Error, "missing plan"):
            self.overview("WEB-1", "WEB-2")
        self.assertEqual(self.overview("WEB-1")["counts"]["selected"], 1)
