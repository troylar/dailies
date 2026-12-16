"""Compare real queued and accepted positions using isolated publisher and receiver stores."""

import io
import json
import os
import unittest
from contextlib import closing, redirect_stdout
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import patch

from dailies import cli, sharing, team_checkpoints, team_compare, team_grants, vault
from dailies.storage import Store
from dailies.tracker import Error
from tests import test_team_outbox


class Compare(unittest.TestCase):
    def setUp(self):
        self.source = test_team_outbox.Outbox()
        self.addCleanup(self.source.doCleanups)
        self.source.setUp()
        self.root = self.source.root
        self.receiver = self.root / "compare.vault"
        self.grant = ["--grant", str(self.source.grant)]
        self.key = ["--recipient-key", str(self.root / "reader.key")]

    def compare(self, side="publisher", expect=None, *, text=False):
        args = ["team-compare", side, *self.grant]
        path = self.source.db
        if side == "receiver":
            args.extend(self.key)
            path = self.receiver
        if expect is not None:
            args.extend(["--expect", expect])
        with patch.dict(os.environ, DAILIES_DB=str(path)), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(args if text else [*args, "--json"]), 0)
        raw = out.getvalue()
        for private in ("Private", "P-1", "Portal", "Sam", str(self.root), self.source.local["recipient"]):
            self.assertNotIn(private, raw)
        if text:
            return raw
        result = json.loads(raw)
        self.assertEqual(result["schema"], "dailies.team-compare.v1")
        self.assertEqual(result["delivery"], "unknown")
        self.assertEqual(result["side"], side)
        return result

    def test_publisher_without_folder_and_access_holds(self):
        self.assertEqual(self.compare()["status"], "empty")
        empty = self.compare(text=True)
        self.assertIn("No batches recorded", empty)
        self.assertNotIn("dc1-", empty)
        self.assertNotIn("Queued through", empty)
        self.source.send()
        self.source.folder.rename(self.root / "offline")
        self.assertIn("Queued through batch 1", self.compare(text=True))
        code = self.compare()["code"]
        for bad in ("invalid", code, code.replace("-p-1-", "-r-4097-")):
            with self.assertRaisesRegex(Error, "opposite side"):
                self.compare(expect=bad)
        with self.assertRaisesRegex(Error, "recipient-key"):
            team_compare.command(str(self.source.db), "receiver", self.grant[1], None, None)
        self.source.authorize(enabled=False)
        self.assertEqual(self.compare()["status"], "suspended")
        self.source.authorize()
        with patch.object(
            team_grants, "read_grant", side_effect=[self.source.grant.read_bytes(), b"changed"]
        ):
            with self.assertRaisesRegex(Error, "grant changed"):
                self.compare()
        with self.source.conn:
            self.source.conn.execute("UPDATE progress_outbox SET digest='invalid'")
        with self.assertRaisesRegex(Error, "invalid batch history"):
            self.compare()
        with self.source.conn:
            sharing.pause(SimpleNamespace(db=self.source.conn, clock=lambda: 1780000000), "hold", "Sam")
        with self.assertRaisesRegex(Error, "paused"):
            self.compare()

    def receive(self, path=None):
        args = ["team-receive", *self.grant, *self.key, "--json"]
        if path:
            args.extend(["--file", path])
        with patch.dict(os.environ, DAILIES_DB=str(self.receiver)), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(args), 0)
        return json.loads(out.getvalue())

    def setup_vault(self):
        ring = self.enterContext(patch.object(vault, "backend")).return_value
        keys = {}
        ring.get_password.side_effect = lambda service, name: keys.get(name)
        ring.set_password.side_effect = lambda service, name, value: keys.update({name: value})
        with redirect_stdout(io.StringIO()):
            vault.create(self.receiver)
        self.receive()

    @unittest.skipUnless(find_spec("sqlcipher3"), "Requires SQLCipher")
    def test_lost_tail_replay_and_disagreement(self):
        self.setup_vault()
        self.assertEqual(self.compare("receiver")["status"], "empty")
        first, second, third = [self.source.send()["file"] for _ in range(3)]
        queue = self.source.conn.execute("SELECT * FROM progress_outbox").fetchall()
        self.receive(first)
        publisher = self.compare()["code"]
        behind = self.compare("receiver", publisher)
        self.assertEqual((behind["status"], behind["next_position"]), ("behind", 2))
        self.assertIn("Review batch 2", self.compare("receiver", publisher, text=True))
        ahead = self.compare(expect=behind["code"])
        self.assertEqual((ahead["status"], ahead["matched_through"]), ("ahead", 1))
        self.receive(third)
        gap = self.compare("receiver", publisher)
        self.assertEqual((gap["status"], gap["batch"]), ("gap", 2))
        self.assertNotIn("code", gap)
        self.receive(second)
        self.receive(second)
        matched = self.compare("receiver", publisher)
        self.assertEqual(matched["matched_through"], 3)
        self.assertEqual(self.compare(expect=matched["code"])["status"], "matched")
        self.assertIn("Accepted through batch 3", self.compare("receiver", publisher, text=True))
        self.assertEqual(self.source.conn.execute("SELECT * FROM progress_outbox").fetchall(), queue)
        with self.source.conn:
            self.source.conn.execute("UPDATE progress_outbox SET digest=? WHERE position=3", ("0" * 64,))
        different = self.compare(expect=matched["code"])
        self.assertEqual(different["status"], "different")
        self.assertNotIn("code", different)
        with self.source.conn:
            self.source.conn.execute("DELETE FROM progress_outbox WHERE position=3")
        self.assertIn("Confirm the authoritative tracker", self.compare(expect=matched["code"], text=True))

        with closing(Store(self.receiver, existing=True).db) as db, db:
            db.execute("UPDATE progress_streams SET dispute=3")
        conflict = self.compare("receiver")
        self.assertEqual(conflict["status"], "conflict")
        self.assertNotIn("code", conflict)
        self.source.authorize(epoch=2)
        self.receive()
        self.assertEqual(self.compare("receiver", publisher)["status"], "wrong-grant")
        args = (self.receiver, "pilot", self.source.local["public_key"])
        team_checkpoints.retire(*args, team_checkpoints.retire(*args, None)["confirmation"])
        retired = self.compare("receiver")
        self.assertEqual(retired["status"], "retired")
        self.assertNotIn("code", retired)

    @unittest.skipUnless(find_spec("sqlcipher3"), "Requires SQLCipher")
    def test_missing_intermediate_digest_with_intact_head(self):
        self.setup_vault()
        for _ in range(3):
            self.receive(self.source.send()["file"])
        publisher = self.compare()["code"]
        self.assertEqual(self.compare("receiver", publisher)["status"], "matched")
        with closing(Store(self.receiver, existing=True).db) as db, db:
            db.execute("DELETE FROM progress_batches WHERE position=2")
        with self.assertRaisesRegex(Error, "Incomplete receiver history"):
            self.compare("receiver", publisher)
        with self.assertRaisesRegex(Error, "Incomplete receiver history"):
            self.compare("receiver")
