"""Offline publisher grant reconciliation, including partial inventories."""

import io
import json
import unittest
import uuid
from contextlib import redirect_stdout

from dailies import cli, team, team_batches, team_inventory
from dailies.tracker import Error
from tests import test_team_outbox


class Inventory(unittest.TestCase):
    def setUp(self):
        t = self.t = test_team_outbox.Outbox()
        self.addCleanup(t.doCleanups)
        t.setUp()

    def inspect(self, *files, text=False):
        args = ["team-grant", "inventory", "--recipient-id", self.t.local["recipient"]]
        for file in files:
            args.extend(["--grant", str(file)])
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(args if text else [*args, "--json"]), 0)
        raw = out.getvalue()
        for private in (
            str(self.t.root),
            self.t.local["recipient"],
            self.t.local["public_key"],
            "Secret plan",
            "Unrelated",
            "Private task",
        ):
            self.assertNotIn(private, raw)
        return raw if text else json.loads(raw)

    def register(self, name, **changes):
        grant = dict(self.t.local, stream=str(uuid.uuid4()), **changes)
        path = self.t.root / name
        path.write_text(json.dumps(grant))
        with self.t.conn as db:
            db.execute(
                "INSERT INTO progress_grants VALUES (?,?,?)",
                (team_batches.contract(grant), grant["epoch"], team.digest(grant)),
            )
        return path

    def test_current_and_missing(self):
        t = self.t
        empty = self.inspect(t.grant)
        self.assertEqual((empty["recorded"], empty["status"], empty["unmatched_files"]), (0, "review", [1]))
        t.send()
        plan = self.register("plan.yaml", plan_issue="Secret plan", project="Mobile")
        other = self.register("other.yaml", project="Unrelated", recipient="0" * 64)
        expired = self.register("expired.yaml", expires=1)
        suspended = self.register("disabled.yaml", enabled=False, epoch=2)
        before = list(t.conn.iterdump())
        partial = self.inspect(t.grant, t.grant)
        self.assertEqual((partial["recorded"], partial["unaccounted"], partial["status"]), (5, 4, "review"))
        self.assertEqual(len(partial["items"]), 1)
        self.assertIn("Obtain the remaining", self.inspect(t.grant, text=True))
        files = [other, plan, t.grant, expired, suspended]
        result = self.inspect(*files)
        self.assertEqual(result["schema"], "dailies.team-grant-inventory.v1")
        self.assertEqual(
            (result["status"], result["other_streams"], result["unaccounted"]), ("accounted", 1, 0)
        )
        self.assertEqual(
            [(item["file"], item["kind"], item["state"]) for item in result["items"]],
            [
                (2, "plan", "enabled"),
                (3, "counts", "enabled"),
                (4, "counts", "expired"),
                (5, "counts", "suspended"),
            ],
        )
        self.assertIn("File 2 · enabled · Mobile · plan", self.inspect(*files, text=True))
        self.assertEqual(before, list(t.conn.iterdump()))

    def test_mismatched_files(self):
        t = self.t
        t.send()
        stale = t.root / "stale.yaml"
        for changes in (dict(epoch=2), dict(project="Unrelated"), dict(source=str(uuid.uuid4()))):
            stale.write_text(json.dumps(dict(t.local, **changes)))
            result = self.inspect(stale, t.grant)
            self.assertEqual(
                (result["unmatched_files"], result["items"][0]["file"], result["status"]),
                ([1], 2, "review"),
            )
            self.assertIn("Check stale or unknown files · 1", self.inspect(stale, text=True))

    def test_offline_suspension_changes_the_matching_file(self):
        t = self.t
        t.send()
        disabled = t.root / "disabled.yaml"
        disabled.write_text(json.dumps(dict(t.local, enabled=False, epoch=2)))
        args = ["team-suspend", "--previous", str(t.grant), "--grant", str(disabled), "--json"]
        with redirect_stdout(io.StringIO()) as preview:
            cli.main(args)
        with redirect_stdout(io.StringIO()):
            cli.main([*args, "--confirm", json.loads(preview.getvalue())["confirmation"]])
        stale = self.inspect(t.grant)
        self.assertEqual((stale["items"], stale["unaccounted"]), ([], 1))
        current = self.inspect(disabled)
        self.assertEqual(current["items"][0]["state"], "suspended")
        self.assertEqual(current["status"], "accounted")

    def test_refusals(self):
        t = self.t
        t.send()
        for data in (b"Private task: [", b"X" * (team.MAX_TRUST + 1), b"{}"):
            invalid = t.root / "invalid.yaml"
            invalid.write_bytes(data)
            with self.assertRaisesRegex(Error, "Check grant file 2") as exc:
                self.inspect(t.grant, invalid)
            self.assertNotIn("Private", str(exc.exception))
        for data in (
            b"enabled: !!bool SyntheticPrivateValue",
            b"epoch: !!int ''",
            b"expires: !!timestamp SyntheticPrivateValue",
        ):
            invalid.write_bytes(data)
            with self.assertRaisesRegex(Error, "Check grant file 2") as exc:
                self.inspect(t.grant, invalid)
            self.assertNotIn("Synthetic", str(exc.exception))
            self.assertIsNone(exc.exception.__cause__)
        with self.assertRaisesRegex(Error, "fingerprint"):
            team_inventory.inventory(t.db, "abc", [t.grant])
        with self.assertRaisesRegex(Error, "publishing"):
            team_inventory.inventory("receiver.vault", t.local["recipient"], [t.grant])
        with self.assertRaisesRegex(Error, "1024"):
            team_inventory.inventory(t.db, t.local["recipient"], [t.grant] * 1025)
        with t.conn as db:
            db.execute("DROP TABLE progress_outbox")
        with self.assertRaisesRegex(Error, "Incomplete"):
            self.inspect(t.grant)
