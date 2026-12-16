"""Local setup and a real encrypted handoff between synthetic workspaces."""

import io
import json
import os
import unittest
from contextlib import closing, redirect_stdout
from importlib.util import find_spec
from unittest.mock import patch

from dailies import cli, policy, sharing, team, team_checkpoints, team_crypto, team_grants, vault
from dailies.storage import Store
from dailies.tracker import Error
from tests import test_team_outbox


class Grants(unittest.TestCase):
    def setUp(self):
        t = self.t = test_team_outbox.Outbox()
        self.addCleanup(t.doCleanups)
        t.setUp()
        t.grant.unlink()
        self.w = t.root / "received.vault"
        self.reader = t.root / "reader.key"
        self.copy = t.root / "received.yaml"

    def prepare(self, *, text=False, **changes):
        t = self.t
        opts = dict(
            project="Portal",
            exchange="pilot",
            signing_key=t.root / "publisher.key",
            recipients=t.root / "recipients.yaml",
            output=t.grant,
            expires="2099-01-01",
        )
        opts.update(changes)
        with redirect_stdout(io.StringIO()) as output:
            cli.main(
                [
                    "team-grant",
                    "prepare",
                    *(x for k, v in opts.items() for x in ("--" + k.replace("_", "-"), str(v))),
                    *([] if text else ["--json"]),
                ]
            )
        return output.getvalue() if text else json.loads(output.getvalue())

    def receiver(self):
        ring = self.enterContext(patch.object(vault, "backend")).return_value
        keys = {}
        ring.get_password.side_effect = lambda service, name: keys.get(name)
        ring.set_password.side_effect = lambda service, name, value: keys.update({name: value})
        with redirect_stdout(io.StringIO()):
            vault.create(self.w)

    def check(self, expected, *, text=False, key=None):
        with patch.dict(os.environ, DAILIES_DB=str(self.w)), redirect_stdout(io.StringIO()) as output:
            cli.main(
                [
                    "team-grant",
                    "check",
                    "--grant",
                    str(self.copy),
                    "--recipient-key",
                    str(key or self.reader),
                    "--expect",
                    expected,
                    *([] if text else ["--json"]),
                ]
            )
        return output.getvalue() if text else json.loads(output.getvalue())

    def test_prepare(self):
        t = self.t
        prepared = self.prepare()
        original = t.grant.read_bytes()
        grant = policy.load_yaml(original.decode())
        self.assertEqual(grant, dict(t.local, stream=prepared["stream"], expires=4070908800))
        self.assertEqual(prepared["schema"], "dailies.team-grant.v1")
        self.assertEqual(prepared["digest"], team.digest(grant))
        self.assertEqual(t.grant.stat().st_mode & 0o077, 0)
        self.assertNotIn("Private", original.decode())
        self.assertNotIn(str(t.root), json.dumps(prepared))
        self.assertFalse(
            t.conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'progress_%'").fetchall()
        )
        with self.assertRaisesRegex(Error, "already exists"):
            self.prepare()
        self.assertEqual(t.grant.read_bytes(), original)
        other = t.root / "other.yaml"
        human = self.prepare(output=other, text=True)
        self.assertNotIn(grant["stream"], human)
        self.assertIn("Publisher · Prepared", human)
        self.assertIn("2099-01-01 00:00:00 UTC", human)
        self.assertIn(team.digest(policy.load_yaml(other.read_text())), human)

    def test_pause_during_setup(self):
        original = team_grants.yaml.safe_dump

        def pause(*args, **kwargs):
            with closing((writer := Store(self.t.db)).db), writer.db:
                sharing.pause(writer, "incident", "Sam")
            return original(*args, **kwargs)

        with patch.object(team_grants.yaml, "safe_dump", pause), self.assertRaisesRegex(Error, "paused"):
            self.prepare()
        self.assertFalse(self.t.grant.exists())

    def test_phantom_project(self):
        with self.t.conn:
            self.t.conn.execute("UPDATE summaries SET project='Phantom'")
        with self.assertRaisesRegex(Error, "matching issue plan"):
            self.prepare(project="Phantom")
        self.assertFalse(self.t.grant.exists())

    def test_invalid_prepare(self):
        with self.assertRaisesRegex(Error, "future"):
            self.prepare(expires="2000-01-01")
        with self.assertRaisesRegex(Error, "project"):
            self.prepare(project="Absent")
        with self.assertRaisesRegex(Error, "progress stream"):
            self.prepare(exchange="Bad name")
        with self.assertRaisesRegex(Error, "signing key"):
            self.prepare(signing_key=self.reader)
        with self.assertRaisesRegex(Error, "writable"):
            self.prepare(output=self.t.root / "missing" / "private.yaml")
        identity = team_crypto.keygen(self.t.root / "second.key")
        extra = self.t.root / "extra.yaml"
        extra.write_text(
            json.dumps([*json.loads((self.t.root / "recipients.yaml").read_text()), identity["public_key"]])
        )
        with self.assertRaisesRegex(Error, "exactly one"):
            self.prepare(recipients=extra)
        with closing((store := Store(self.t.db)).db), store.db:
            sharing.pause(store, "incident", "Sam")
        with self.assertRaisesRegex(Error, "paused"):
            self.prepare()
        self.assertFalse(self.t.grant.exists())
        with patch.dict(os.environ, DAILIES_DB=str(self.w)), self.assertRaisesRegex(Error, "publishing"):
            self.prepare()

    def test_bad_receiver_input(self):
        doc = self.t.local
        with self.assertRaisesRegex(Error, "receiving"):
            team_grants.check(self.t.db, self.copy, self.reader, "bad")
        with self.assertRaisesRegex(Error, "UTF-8"):
            self.check("bad")
        self.copy.write_text("title: [PRIVATE")
        with self.assertRaisesRegex(Error, "UTF-8") as err:
            self.check("bad")
        self.assertNotIn("PRIVATE", str(err.exception))
        self.copy.write_text(json.dumps(doc))
        with self.assertRaisesRegex(Error, "digest"):
            self.check("0" * 64)
        with self.assertRaisesRegex(Error, "recipient key"):
            self.check(team.digest(doc), key=self.t.root / "absent")
        other = self.t.root / "other.key"
        team_crypto.keygen(other)
        with self.assertRaisesRegex(Error, "another recipient"):
            self.check(team.digest(doc), key=other)
        for disabled in (dict(doc, enabled=False), dict(doc, expires=1)):
            self.copy.write_text(json.dumps(disabled))
            with self.assertRaisesRegex(Error, "future"):
                self.check(team.digest(disabled))

    @unittest.skipUnless(find_spec("sqlcipher3"), "Requires SQLCipher")
    def test_handoff(self):
        self.receiver()
        result = self.prepare()
        doc = policy.load_yaml(self.t.grant.read_text())
        self.copy.write_text(json.dumps(doc, indent=2))
        digest = result["digest"]
        self.assertEqual(self.check(digest), dict(result, status="matched", role="receiver"))
        self.assertIn("Matched", self.check(digest, text=True))
        with closing(Store(self.w, read_only=True).db) as db:
            self.assertFalse(
                db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'progress_%'").fetchall()
            )
        self.t.send()
        with patch.dict(os.environ, DAILIES_DB=str(self.w)), redirect_stdout(io.StringIO()) as receipt:
            cli.main(
                [
                    "team-receive",
                    "--folder",
                    str(self.t.folder),
                    "--grant",
                    str(self.copy),
                    "--recipient-key",
                    str(self.reader),
                    "--json",
                ]
            )
        self.assertEqual(json.loads(receipt.getvalue())["observations"], 1)
        self.assertEqual(self.check(digest)["status"], "matched")
        different = dict(doc, epoch=2)
        self.copy.write_text(json.dumps(different))
        with self.assertRaisesRegex(Error, "different grant"):
            self.check(team.digest(different))
        self.copy.write_text(json.dumps(doc))
        args = (self.w, doc["exchange"], doc["public_key"])
        team_checkpoints.retire(*args, team_checkpoints.retire(*args, None)["confirmation"])
        with self.assertRaisesRegex(Error, "retired"):
            self.check(digest)
        with closing(Store(self.w, read_only=True).db) as db:
            self.assertEqual(db.execute("SELECT epoch,cursor FROM progress_streams").fetchall(), [(1, 1)])
