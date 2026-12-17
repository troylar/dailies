"""Local loss response with synthetic recipients and encrypted publisher fixtures."""

import io
import json
import os
import unittest
import uuid
from contextlib import redirect_stdout
from unittest.mock import patch

from dailies import cli, team_batches, team_blocks, team_crypto, team_grants, team_plans
from dailies.tracker import Error
from tests import test_team_crypto, test_team_grants, test_team_outbox, test_team_pipe


def command(*args, text=False):
    with redirect_stdout(io.StringIO()) as out:
        cli.main([*args, *([] if text else ["--json"])])
    return out.getvalue() if text else json.loads(out.getvalue())


def block(db, recipient):
    preview = team_blocks.command(db, recipient, None)
    return team_blocks.command(db, recipient, preview["confirmation"])


class Blocks(unittest.TestCase):
    def fixture(self, cls):
        case = cls()
        self.addCleanup(case.doCleanups)
        case.setUp()
        return case

    def test_offline_preview_and_binding(self):
        t = self.fixture(test_team_outbox.Outbox)
        t.folder.rmdir()
        recipient = t.local["recipient"]
        args = ["team-grant", "block-recipient", "--recipient-id", recipient]
        original = list(t.conn.iterdump())
        preview = command(*args)
        token = preview["confirmation"]
        self.assertEqual(
            (preview["status"], preview["changed"], preview["recipient"]), ("preview", False, recipient)
        )
        self.assertIn("--confirm " + token, command(*args, text=True))
        with self.assertRaisesRegex(Error, "Preview again"):
            team_blocks.command(t.db, "0" * 64, token)
        with self.assertRaisesRegex(Error, "fingerprint"):
            team_blocks.command(t.db, "abc", None)
        with self.assertRaisesRegex(Error, "publishing workspace"):
            team_blocks.command(t.root / "test.vault", recipient, None)
        with self.assertRaisesRegex(Error, "Preview again"):
            team_blocks.command(t.root / "testing.db", recipient, token)
        self.assertEqual(list(t.conn.iterdump()), original)
        result = command(*args, "--confirm", token)
        self.assertTrue(result["changed"])
        self.assertEqual(result["status"], "blocked")
        self.assertFalse(command(*args, "--confirm", token)["changed"])
        self.assertIsNone(command(*args)["confirmation"])
        self.assertIn("fresh backup", command(*args, text=True))
        self.assertFalse(t.folder.exists())

    def test_current_and_future_streams(self):
        t = self.fixture(test_team_outbox.Outbox)
        t.send()
        queue = t.conn.execute("SELECT * FROM progress_outbox").fetchall()
        events = t.conn.execute("SELECT * FROM events").fetchall()
        recipient = t.local["recipient"]
        block(t.db, recipient)
        args = ["team-grant", "inventory", "--recipient-id", recipient, "--grant", str(t.grant)]
        inventory = command(*args)
        self.assertTrue(inventory["recipient_blocked"])
        self.assertEqual(inventory["items"][0]["state"], "enabled")
        self.assertIn("key blocked", command(*args, text=True))
        for action in (t.inspect, t.send, lambda: t.send("--replay", "1")):
            with self.assertRaisesRegex(Error, "key blocked"):
                action()
        t.authorize(epoch=2)
        with self.assertRaisesRegex(Error, "key blocked"):
            t.send()
        t.authorize(stream=str(uuid.uuid4()), plan_issue="P-1")
        with self.assertRaisesRegex(Error, "key blocked"):
            team_plans.preview(t.db, t.grant)
        with self.assertRaisesRegex(Error, "key blocked"):
            t.send("--plan", "0" * 64)
        self.assertEqual(t.conn.execute("SELECT * FROM progress_outbox").fetchall(), queue)
        self.assertEqual(t.conn.execute("SELECT * FROM events").fetchall(), events)
        replacement = team_crypto.keygen(t.root / "replacement.key")
        (t.root / "recipients.yaml").write_text(json.dumps([replacement["public_key"]]))
        t.authorize(stream=str(uuid.uuid4()), recipient=replacement["recipient"])
        self.assertEqual(t.send()["position"], 1)

    def test_racing_publication(self):
        t = self.fixture(test_team_outbox.Outbox)
        original = team_crypto.fingerprint

        def at_output(data):
            block(t.db, t.local["recipient"])
            return original(data)

        # The file name is derived from the queued payload after the queue commit.
        with (
            patch.object(team_batches, "team_crypto", wraps=team_crypto) as crypto,
            self.assertRaisesRegex(Error, "key blocked"),
        ):
            crypto.fingerprint.side_effect = at_output
            t.send()
        self.assertEqual(t.conn.execute("SELECT count(*) FROM progress_outbox").fetchone(), (1,))
        self.assertFalse(list(t.folder.iterdir()))

    def test_grant_preparation(self):
        g = self.fixture(test_team_grants.Grants)
        t = g.t
        original = team_grants.yaml.safe_dump

        def during_setup(*args, **kwargs):
            block(t.db, t.local["recipient"])
            return original(*args, **kwargs)

        with (
            patch.object(team_grants.yaml, "safe_dump", during_setup),
            self.assertRaisesRegex(Error, "key blocked"),
        ):
            g.prepare()
        with self.assertRaisesRegex(Error, "key blocked"):
            g.prepare()
        self.assertFalse(t.grant.exists())

    @unittest.skipUnless(os.name == "posix", "POSIX pipes only")
    def test_no_pipe_output(self):
        p = self.fixture(test_team_pipe.Pipe)
        block(p.t.db, p.t.local["recipient"])
        reader, writer = p.endpoints()
        with writer, redirect_stdout(writer), self.assertRaisesRegex(Error, "key blocked"):
            cli.main([*p.send, "--issue", "P-1"])
        self.assertEqual(reader.read(), b"")

    def test_snapshot_audience(self):
        t = self.fixture(test_team_crypto.EncryptedTeam)
        block(t.db, team_crypto.recipient_key(t.sam)[2])
        with self.assertRaisesRegex(Error, "key blocked"):
            t.publish()
        self.assertFalse(list(t.folder.iterdir()))
        t.recipients.write_text(json.dumps([t.maya_public]))
        self.assertEqual(t.publish()["revision"], 1)

    def test_large_block_list_does_not_scan_on_snapshot(self):
        t = self.fixture(test_team_crypto.EncryptedTeam)
        db = t.writer.db
        with db:
            db.executemany(
                "INSERT INTO metadata VALUES (?, '1')",
                ((team_blocks.PREFIX + f"{n:064x}",) for n in range(10_000)),
            )
        # A full scan of this fixture exceeds the instruction budget even on a fast machine.
        db.set_progress_handler(lambda: 1, 10_000)
        try:
            self.assertTrue(team_blocks.blocked(db, f"{9999:064x}"))
            self.assertEqual(t.publish()["revision"], 1)
        finally:
            db.set_progress_handler(None, 0)

    def test_restore_checkpoint(self):
        t = self.fixture(test_team_outbox.Outbox)
        old, current, target = (t.root / name for name in ("before.db", "after.db", "restore.db"))
        command("backup", str(old))
        block(t.db, t.local["recipient"])
        checkpoint = command("grant-checkpoint")
        self.assertEqual(checkpoint["blocked_recipients"], 1)
        command("backup", str(current))
        with patch.dict(os.environ, DAILIES_DB=str(target)):
            with self.assertRaisesRegex(Error, "checkpoint mismatch"):
                command("restore", str(old), "--grant-checkpoint", checkpoint["checkpoint"])
            self.assertFalse(target.exists())
            command("restore", str(current), "--grant-checkpoint", checkpoint["checkpoint"])
            self.assertEqual(command("grant-checkpoint"), checkpoint)
            with self.assertRaisesRegex(Error, "Publication paused"):
                t.send()
            pause = command("sharing", "status")["pauses"][0]["id"]
            command("sharing", "resume", pause, text=True)
            with self.assertRaisesRegex(Error, "key blocked"):
                t.send()
        with t.conn:
            t.conn.execute(
                "UPDATE metadata SET value='damaged' WHERE key=?",
                (team_blocks.PREFIX + t.local["recipient"],),
            )
        with self.assertRaisesRegex(Error, "Invalid local recipient"):
            command("grant-checkpoint")
        with self.assertRaisesRegex(Error, "key blocked"):
            t.send()
