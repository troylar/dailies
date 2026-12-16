"""Transport uses isolated POSIX pipes and the same grant, queue and protected receiver."""

import io
import json
import os
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from importlib.util import find_spec
from unittest.mock import patch

from dailies import cli, sharing, team_batches, team_pipe
from dailies.storage import Store
from dailies.tracker import Error
from tests import test_team_grants


@unittest.skipUnless(os.name == "posix", "POSIX pipes only")
class Pipe(unittest.TestCase):
    def setUp(self):
        self.g = test_team_grants.Grants()
        self.addCleanup(self.g.doCleanups)
        self.g.setUp()
        self.t = self.g.t
        self.t.authorize(allow_pipe=True)
        self.send = [
            "team-send",
            "--pipe",
            "--grant",
            str(self.t.grant),
            "--signing-key",
            str(self.t.root / "publisher.key"),
            "--recipients",
            str(self.t.root / "recipients.yaml"),
        ]
        self.receive = [
            "team-receive",
            "--pipe",
            "--grant",
            str(self.t.grant),
            "--recipient-key",
            str(self.g.reader),
            "--json",
        ]

    def endpoints(self):
        r, w = os.pipe()
        return self.enterContext(os.fdopen(r, "rb", buffering=0)), self.enterContext(
            os.fdopen(w, "wb", buffering=0)
        )

    def output(self, *selection):
        r, w = self.endpoints()
        with w, redirect_stdout(w), redirect_stderr(io.StringIO()) as result:
            self.assertEqual(cli.main([*self.send, *selection]), 0)
        self.assertIn("Delivery unknown", result.getvalue())
        return r.read()

    def accept(self, body):
        r, w = self.endpoints()
        with w:
            self.assertEqual(w.write(body), len(body))
        with (
            patch.dict(os.environ, DAILIES_DB=str(self.g.w)),
            patch("sys.stdin", r),
            redirect_stdout(io.StringIO()) as receipt,
        ):
            cli.main(self.receive)
        return json.loads(receipt.getvalue())

    def test_restrictions(self):
        t = self.t
        for invalid in (1, False, "true", None):
            with self.assertRaisesRegex(Error, "Invalid progress"):
                team_batches.contract(dict(t.local, allow_pipe=invalid))
        with self.assertRaisesRegex(Error, "Omit --json"):
            self.output("--issue", "P-1", "--json")
        with self.assertRaisesRegex(Error, "follow"):
            cli.main([*self.receive, "--follow"])
        with (
            open(os.devnull, "wb") as plain,
            redirect_stdout(plain),
            self.assertRaisesRegex(Error, "POSIX pipe"),
        ):
            cli.main([*self.send, "--issue", "P-1"])
        for opts in ({}, {"allow_pipe": True, "enabled": False}, {"allow_pipe": True, "expires": 1}):
            t.authorize(**opts)
            for invoke in (lambda: self.output("--issue", "P-1"), lambda: self.accept(b"x")):
                with self.assertRaisesRegex(Error, "Folder-only|suspended"):
                    invoke()
        self.assertFalse(
            t.conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'progress_%'").fetchall()
        )
        self.assertFalse(self.g.w.exists())
        self.assertFalse(list(t.folder.iterdir()))

    def test_limits(self):
        r, w = self.endpoints()
        with patch.object(team_pipe, "TIMEOUT", 0.005), self.assertRaisesRegex(Error, "timed out"):
            team_pipe.read(r.fileno(), 10)
        self.assertTrue(os.get_blocking(r.fileno()))
        w.write(b"hello")
        with self.assertRaisesRegex(Error, "exceeds"):
            team_pipe.read(r.fileno(), 4)
        w.close()
        with self.assertRaisesRegex(Error, "Empty"):
            team_pipe.read(r.fileno(), 4)
        with self.assertRaisesRegex(Error, "Unreadable"):
            self.accept(b"{}{}")
        self.assertFalse(self.g.w.exists())

    def test_pipe_error_can_replay(self):
        r, w = self.endpoints()
        r.close()
        with redirect_stdout(w), self.assertRaisesRegex(Error, "--replay 1"):
            cli.main([*self.send, "--issue", "P-1"])
        body = self.output("--replay", "1")
        self.assertNotIn(b"Private", body)
        self.assertEqual(body, self.t.conn.execute("SELECT payload FROM progress_outbox").fetchone()[0])
        with self.t.conn:
            self.t.conn.execute("UPDATE progress_outbox SET payload=?", (body + b" ",))
        with self.assertRaisesRegex(Error, "--replay 1"):
            self.output("--replay", "1")

    def test_policy_changes_between_chunks(self):
        original = team_pipe.ready
        write = os.write

        def first(fd, data):
            return write(fd, data[:32])

        for reason in ("grant", "pause"):
            r, w = self.endpoints()
            waits = []

            def ready(*args, waits=waits, reason=reason, **kwargs):
                original(*args, **kwargs)
                if waits:
                    if reason == "grant":
                        self.t.authorize(allow_pipe=True, epoch=2)
                    else:
                        with closing((store := Store(self.t.db)).db), store.db:
                            store.db.execute("BEGIN IMMEDIATE")
                            sharing.pause(store, "review", "Sam")
                waits.append(True)

            self.t.authorize(allow_pipe=True)
            selection = ["--issue", "P-1"] if reason == "grant" else ["--replay", "1"]
            with (
                w,
                redirect_stdout(w),
                patch.object(team_pipe, "ready", ready),
                patch.object(os, "write", first),
                self.assertRaisesRegex(Error, "--replay 1"),
            ):
                cli.main([*self.send, *selection])
            self.assertEqual(len(r.read()), 32)
        self.assertFalse(list(self.t.folder.iterdir()))

    @unittest.skipUnless(find_spec("sqlcipher3"), "Requires SQLCipher")
    def test_cross_route_replay(self):
        self.g.receiver()
        t = self.t
        t.grant.unlink()
        args = [
            "team-grant",
            "prepare",
            "--allow-pipe",
            "--project",
            "Portal",
            "--exchange",
            "pilot",
            "--expires",
            "2099-01-01",
            "--output",
            str(t.grant),
            *self.send[4:],
        ]
        with redirect_stdout(io.StringIO()) as out:
            cli.main([*args, "--json"])
        result = json.loads(out.getvalue())
        self.assertTrue(result["allow_pipe"])
        self.g.copy.write_bytes(t.grant.read_bytes())
        self.assertIn("folders and process pipes", self.g.check(result["digest"], text=True))
        body = self.output("--issue", "P-1")
        self.assertEqual(self.accept(body)["cursor"], 1)
        self.assertEqual(self.accept(body)["observations"], 1)
        copy = t.send("--replay", "1")
        self.assertEqual((t.folder / os.path.basename(copy["file"])).read_bytes(), body)
        receipt = team_batches.command(self.g.w, t.grant, self.g.reader, folder=t.folder)
        self.assertEqual((receipt["advanced"], receipt["observations"]), (0, 1))
