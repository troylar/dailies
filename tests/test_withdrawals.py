"""Use isolated accounts for both the workspace and its separate receipt store."""

import io
import json
import os
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, recovery, web, withdrawals
from dailies.storage import Store
from dailies.tracker import Error


class NoteWithdrawal(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "work.db"
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=str(self.root),
                DAILIES_DB=str(self.path),
                DAILIES_USER="demo",
                DAILIES_SESSION="",
                DAILIES_FEATURE="",
            )
        )
        self.run_cli("plan", "A", "Demo")
        self.run_cli("add", "A", "Check")
        self.run_cli("note", "A", "**synthetic-private-note**", "--markdown", "--task", "1")
        self.run_cli("note", "A", "Keep this one")
        self.uid = json.loads(self.run_cli("withdraw", "A", "--json"))[-1]["note"]
        self.archive = self.root / "before.db"
        recovery.snapshot(self.path, self.archive)

    def run_cli(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(list(args))
        return out.getvalue()

    def check(self, path):
        with patch.dict(os.environ, DAILIES_DB=str(path)):
            self.assertIn("[Note withdrawn]", self.run_cli("timeline", "A", "--json"))
            self.assertIn("Keep this one", self.run_cli("timeline", "A", "--json"))
            if path != self.path:
                with self.assertRaisesRegex(Error, "Publication paused"):
                    self.run_cli("events")
                [review] = json.loads(self.run_cli("sharing", "status", "--json"))["pauses"]
                self.assertEqual(review["reason"], "restore")
                self.run_cli("sharing", "resume", review["id"])
            self.assertNotIn("synthetic-private-note", self.run_cli("events"))
            self.assertNotIn("synthetic-private-note", str(web.view(path, "view=work&key=A", None, False)))
            rows = json.loads(self.run_cli("withdraw", "A", "--json"))
            self.assertEqual([r["withdrawn"] for r in rows], [False, True])
            self.assertEqual(rows[-1]["note"], self.uid)
            store = Store(path, read_only=True)
            with closing(store.db):
                self.assertNotIn("synthetic-private-note", "\n".join(store.db.iterdump()))
                self.assertEqual(
                    sum(e.get("topic") == "dailies.withdrawal.v1" for e in store.read("A").events), 1
                )

    def test_acknowledgment(self):
        body = "Private fixture"
        output = self.run_cli("note", "A", body)
        self.assertNotIn(body, output)
        self.assertIn(json.loads(self.run_cli("withdraw", "A", "--json"))[0]["note"], output)
        with patch("sys.stdin", io.StringIO(body)):
            result = json.loads(
                self.run_cli("note", "A", "-", "--markdown", "--task", "1", "--check-in", "--json")
            )
        self.assertEqual(set(result), {"note", "kind", "id", "at", "check_in", "markdown"})
        self.assertEqual(result["id"], 1)
        self.assertNotIn(body, str(result))
        self.assertIn(body, self.run_cli("timeline", "A", "--json"))
        self.run_cli("withdraw", "A", "--note", result["note"])
        self.assertEqual(self.run_cli("timeline", "A", "--json").count(body), 1)

    def test_consumer(self):
        store = Store(self.path)
        with closing(store.db):
            with self.assertRaisesRegex(Error, "Reserved"):
                store.write("A", "record", "dev", topic=withdrawals.TOPIC, payload={})
            events = store.event_batch(0, 100)
            replicas = [{event["id"]: event["data"] for event in events} for _ in range(2)]
            self.run_cli("withdraw", "A", "--note", self.uid)
            [update] = store.event_batch(events[-1]["seq"], 100)
            self.assertEqual(update["data"]["topic"], withdrawals.TOPIC)
            payload = update["data"]["payload"]
            self.assertEqual(payload["note"], self.uid)
            self.assertEqual(payload["target"], events[-2]["id"])
            for replica in replicas:
                replica.pop(payload["target"])
                self.assertNotIn("synthetic-private-note", str(replica))
                self.assertIn("Keep this one", str(replica))

    def test_recover_retirements_from_independent_records(self):
        def save(name):
            path = self.root / name
            result = json.loads(self.run_cli("retirement-checkpoint", "--save", str(path), "--json"))
            return path, result["checkpoint"]

        def flags(exchange):
            return ("team-retire", "--exchange", exchange, "--public-key", "ab" * 32, "--json")

        def retire(exchange):
            token = json.loads(self.run_cli(*flags(exchange)))["confirmation"]
            self.run_cli(*flags(exchange), "--confirm", token)

        empty, zero = save("empty")
        recovery.snapshot(
            self.archive,
            self.root / "clean.db",
            restore=True,
            retirement_checkpoint=zero,
            retirement_records=empty,
        )
        retire("alpha")
        first, one = save("first")
        partial = self.root / "partial.db"
        recovery.snapshot(self.path, partial)
        retire("beta")
        with patch("dailies.team_checkpoints.MAX_RECORDS", 1):
            with self.assertRaisesRegex(Error, "Too many"):
                save("over-limit")
            self.assertFalse((self.root / "over-limit").exists())
            with self.assertRaisesRegex(Error, "too large"):
                recovery.snapshot(
                    self.archive,
                    self.root / "too-big.db",
                    restore=True,
                    retirement_checkpoint=zero,
                    retirement_records=self.archive,
                )
        latest, pin = save("both")
        raw = latest.read_bytes()
        self.assertNotIn(b"alpha", raw)
        self.assertNotIn(b"ab" * 32, raw)
        with self.assertRaises(FileExistsError):
            save("first")
        full = self.root / "full.db"
        recovery.snapshot(self.path, full)
        other = self.root / "other.db"
        with patch.dict(os.environ, DAILIES_DB=str(other)):
            self.run_cli("plan", "A", "Other")
        target = self.root / "new.db"
        with patch.dict(os.environ, DAILIES_DB=str(target)):

            def restore(archive, path, digest):
                self.run_cli(
                    "restore",
                    str(archive),
                    "--retirement-records",
                    str(path),
                    "--retirement-checkpoint",
                    digest,
                )

            with self.assertRaisesRegex(Error, "checkpoint"):
                self.run_cli("restore", str(partial), "--retirement-records", str(latest))
            for source, path, digest in [
                (partial, first, pin),
                (full, first, one),
                (other, latest, pin),
                (partial, latest, zero),
            ]:
                with self.assertRaisesRegex(Error, "mismatch"):
                    restore(source, path, digest)
                self.assertFalse(target.exists())
            for invalid in (b"", raw[:-1], raw + raw.splitlines(keepends=True)[-1], raw + b"bad\n"):
                latest.write_bytes(invalid)
                with self.assertRaisesRegex(Error, "Invalid"):
                    restore(partial, latest, pin)
                self.assertFalse(target.exists())
            latest.write_bytes(raw)
            restore(partial, latest, pin)
            for name in ("alpha", "beta"):
                self.assertTrue(json.loads(self.run_cli(*flags(name)))["retired"])
            self.assertFalse(json.loads(self.run_cli(*flags("gamma")))["retired"])
            self.assertEqual(json.loads(self.run_cli("retirement-checkpoint", "--json"))["checkpoint"], pin)

    def test_retirement_checkpoint(self):
        def current():
            return json.loads(self.run_cli("retirement-checkpoint", "--json"))

        empty = current()
        self.assertEqual(empty["retirements"], 0)
        self.assertIn(empty["checkpoint"], self.run_cli("retirement-checkpoint"))
        with patch.dict(os.environ, DAILIES_DB=str(self.root / "other.db")):
            self.run_cli("plan", "B", "Other")
            unrelated = current()
        self.assertNotEqual(empty, unrelated)
        flags = ("team-retire", "--exchange", "demo", "--public-key", "ab" * 32, "--json")
        token = json.loads(self.run_cli(*flags))["confirmation"]
        self.run_cli(*flags, "--confirm", token)
        pin = current()["checkpoint"]
        self.run_cli(*flags, "--confirm", token)
        self.assertEqual(current(), {"checkpoint": pin, "retirements": 1})
        self.assertNotEqual(pin, empty["checkpoint"])
        latest = self.root / "latest.db"
        recovery.snapshot(self.path, latest)
        target = self.root / "out.db"
        withdrawal = json.loads(self.run_cli("withdrawal-checkpoint", "--json"))["checkpoint"]
        with patch.dict(os.environ, DAILIES_DB=str(target)):
            for archive, digest in (
                (self.archive, pin),
                (latest, unrelated["checkpoint"]),
                (latest, "bad"),
            ):
                with self.assertRaisesRegex(Error, "mismatch"):
                    self.run_cli("restore", str(archive), "--retirement-checkpoint", digest)
                self.assertFalse(target.exists())
            self.run_cli(
                "restore",
                str(latest),
                "--retirement-checkpoint",
                pin,
                "--withdrawal-checkpoint",
                withdrawal,
            )
            self.assertTrue(json.loads(self.run_cli(*flags))["retired"])
        with closing(Store(self.path).db) as db, db:
            db.execute("UPDATE metadata SET value='?' WHERE key GLOB 'team-retired-v1:*'")
        with self.assertRaisesRegex(Error, "Invalid local"):
            current()

    def test_withdrawal_checkpoint(self):
        def current():
            return json.loads(self.run_cli("withdrawal-checkpoint", "--json"))

        empty = current()
        self.assertEqual(empty["receipts"], 0)
        self.assertIn(empty["checkpoint"], self.run_cli("withdrawal-checkpoint"))
        with patch.dict(os.environ, DAILIES_DB=str(self.root / "different.db")):
            self.run_cli("plan", "A", "Different workspace")
            unrelated = current()
        self.assertNotEqual(empty, unrelated)
        self.run_cli("withdraw", "A", "--note", self.uid)
        expected = current()
        self.assertEqual(expected["receipts"], 1)
        self.assertEqual(set(expected), {"checkpoint", "receipts"})
        self.assertEqual(expected, current())
        self.assertNotIn(self.uid, str(expected))
        self.assertNotIn("synthetic", str(expected))
        with closing(Store(self.path, read_only=True).db) as db:
            folder = withdrawals.directory(db)
        out = self.root / "target.db"

        def restore(pin):
            with patch.dict(os.environ, DAILIES_DB=str(out)):
                self.run_cli("restore", str(self.archive), "--withdrawal-checkpoint", pin)

        for invalid in (empty["checkpoint"], unrelated["checkpoint"], "broken"):
            with self.assertRaisesRegex(Error, "mismatch"):
                restore(invalid)
            self.assertFalse(out.exists())
        receipt = next(folder.glob("*.receipt"))
        contents = receipt.read_bytes()
        receipt.write_bytes(b"invalid")
        with self.assertRaisesRegex(Error, "receipts"):
            current()
        with self.assertRaisesRegex(Error, "receipts"):
            restore(expected["checkpoint"])
        self.assertFalse(out.exists())
        receipt.write_bytes(contents)
        saved = folder.rename(self.root / "away")
        with self.assertRaisesRegex(Error, "receipts"):
            current()
        with self.assertRaisesRegex(Error, "mismatch"):
            restore(expected["checkpoint"])
        self.assertFalse(out.exists())
        saved.rename(folder)
        restore(expected["checkpoint"])
        self.check(out)
        with self.assertRaisesRegex(Error, "only to restores"):
            recovery.snapshot(self.path, out, withdrawal_checkpoint=expected["checkpoint"])

    def test_missing_decision_receipt(self):
        uid = json.loads(self.run_cli("decision", "A", "--add", "Private choice", "--json"))["decision"]
        self.run_cli("decision", "A", "--redact", uid)
        self.assertEqual(json.loads(self.run_cli("withdrawal-checkpoint", "--json"))["receipts"], 1)
        with closing(Store(self.path, read_only=True).db) as db:
            folder = withdrawals.directory(db)
        (folder / f"decision-{uid}.receipt").unlink()
        with self.assertRaisesRegex(Error, "receipts"):
            self.run_cli("withdrawal-checkpoint")

    def test_restore(self):
        listed = self.run_cli("withdraw", "A")
        self.assertIn(self.uid, listed)
        self.assertNotIn("synthetic", listed)
        self.assertIn("withdrawn", self.run_cli("withdraw", "A", "--note", self.uid))
        self.check(self.path)
        with self.assertRaisesRegex(Error, "withdrawn"):
            self.run_cli("withdraw", "A", "--note", self.uid)
        for original in (self.path, self.archive):
            out = self.root / ("recovered-" + original.name)
            recovery.snapshot(original, out, restore=True)
            self.check(out)
        with patch.dict(os.environ, DAILIES_DB=str(self.archive)):
            self.assertIn("synthetic-private-note", self.run_cli("timeline", "A", "--json"))

    def test_atomic(self):
        with (
            patch.dict(os.environ, DAILIES_FEATURE="A", DAILIES_SESSION="assistant"),
            self.assertRaisesRegex(Error, "outside"),
        ):
            self.run_cli("withdraw", "A", "--note", self.uid)
        with patch.object(withdrawals, "receipt", side_effect=OSError), self.assertRaises(OSError):
            self.run_cli("withdraw", "A", "--note", self.uid)
        self.assertIn("synthetic-private-note", self.run_cli("timeline", "A", "--json"))
        with closing(Store(self.path).db) as db:
            seq, uid, _ = list(withdrawals.notes(db, "A"))[-1]
            withdrawals.receipt(db, seq, uid)
            withdrawals.receipt(db, 99999, "1" * 32)
            folder = withdrawals.directory(db)
            self.assertTrue(folder.is_relative_to(self.root))
        self.run_cli("withdraw", "A", "--note", uid, "--json")
        (folder / "staging").mkdir()
        recovery.snapshot(self.archive, self.root / "again.db", restore=True)
        next(folder.glob("*.receipt")).write_text("invalid")
        dest = self.root / "failed.db"
        with self.assertRaisesRegex(Error, "receipts"):
            recovery.snapshot(self.archive, dest, restore=True)
        self.assertFalse(dest.exists())

    def test_batch_restore(self):
        with closing(Store(self.path).db) as db:
            for seq, uid, _ in withdrawals.notes(db, "A"):
                withdrawals.receipt(db, seq, uid)
        out = self.root / "batch.db"
        with patch.object(withdrawals, "audit", wraps=withdrawals.audit) as audit:
            recovery.snapshot(self.archive, out, restore=True)
            audit.assert_called_once()
        with closing(Store(out, read_only=True).db) as db:
            self.assertEqual(
                [e["detail"] for _, _, e in withdrawals.notes(db, "A")], [withdrawals.MARKER] * 2
            )
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM events WHERE json_extract(event,'$.topic')=?",
                    (withdrawals.TOPIC,),
                ).fetchone()[0],
                2,
            )

    def test_legacy(self):
        with closing(Store(self.path).db) as db:
            db.execute("UPDATE events SET event=json_remove(event,'$.nonce') WHERE seq=3")
            db.commit()
        legacy = json.loads(self.run_cli("withdraw", "A", "--json"))[-1]["note"]
        self.assertNotEqual(legacy, self.uid)
        self.run_cli("withdraw", "A", "--note", legacy)
        out = self.root / "fork.db"
        recovery.snapshot(self.archive, out, restore=True)
        with patch.dict(os.environ, DAILIES_DB=str(out)):
            self.assertIn("synthetic-private-note", self.run_cli("timeline", "A", "--json"))
