"""A receiver catching up with an independently compared publisher position."""

import io
import json
import os
import sys
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from dailies import cli, team_batches, team_checkpoints, team_wait
from dailies.tracker import Error
from tests import test_team_compare


@unittest.skipUnless(find_spec("sqlcipher3"), "Requires SQLCipher")
class HandoffWait(unittest.TestCase):
    def setUp(self):
        self.c = c = test_team_compare.Compare()
        self.addCleanup(c.doCleanups)
        c.setUp()
        c.setup_vault()
        self.folder = c.root / "east"
        self.folder.mkdir()
        self.west = c.root / "west"
        self.west.mkdir()
        self.files = []
        self.codes = []
        for _ in range(3):
            self.files.append(Path(c.source.send()["file"]).read_bytes())
            self.codes.append(c.compare()["code"])
        self.tick = 0
        self.sleeps = []
        self.arrive = lambda: None
        self.enterContext(patch.object(team_batches, "time", self))
        self.enterContext(patch.object(team_wait, "time", self))

    time = staticmethod(time.time)

    def monotonic(self):
        return self.tick

    def sleep(self, delay):
        self.sleeps.append(delay)
        self.assertLess(len(self.sleeps), 10)
        self.tick += delay
        self.arrive()

    def drop(self, n, folder=None):
        ((folder or self.folder) / f"progress-{n}.json").write_bytes(self.files[n - 1])

    def run_wait(self, *options, code=None, text=False, success=False):
        c = self.c
        args = [
            "team-receive",
            *c.grant,
            *c.key,
            "--folder",
            str(self.folder),
            "--folder",
            str(self.west),
            "--until",
            code or self.codes[-1],
            *options,
        ]
        with patch.dict(os.environ, DAILIES_DB=str(c.receiver)), redirect_stdout(io.StringIO()) as output:
            rc = cli.main(args if text else [*args, "--json"])
        self.assertEqual(rc, 0 if success else 1)
        raw = output.getvalue()
        for secret in ("P-1", "Portal", "Private", str(c.root), "dc1-", c.source.local["recipient"]):
            self.assertNotIn(secret, raw)
        return raw if text else json.loads(raw)

    def test_two_folder_delay_and_duplicate(self):
        self.drop(1)

        def arrive():
            if len(self.sleeps) == 1:
                self.drop(3, self.west)
            else:
                self.drop(2)
                self.drop(2, self.west)

        self.arrive = arrive
        result = self.run_wait("--interval", "2", success=True)
        self.assertEqual(
            result,
            dict(
                schema="dailies.team-wait.v1",
                status="matched",
                last_status="matched",
                position=3,
                elapsed_ms=4000,
                delivery="unknown",
            ),
        )
        self.assertEqual(self.c.compare("receiver")["position"], 3)
        self.assertEqual(self.sleeps, [2, 2])
        self.assertIn("histories match", self.run_wait(success=True, text=True))
        self.assertEqual(len(list(self.folder.iterdir())), 2)

    def test_second_receiver_completes_wait_without_touching_watched_folders(self):
        self.drop(1)
        other = self.c.root / "independent"
        other.mkdir()
        self.drop(2, other)
        self.drop(3, other)

        def arrive():
            if len(self.sleeps) == 1:
                receipt = team_batches.command(
                    self.c.receiver, self.c.source.grant, self.c.key[1], folder=[other]
                )
                self.assertEqual(receipt["cursor"], 3)

        self.arrive = arrive
        result = self.run_wait("--timeout", "21", success=True)
        self.assertEqual(result["status"], "matched")
        self.assertEqual(self.sleeps, [10])

    def test_conflict_from_another_receiver_wakes_idle_wait(self):
        self.drop(1)
        source = self.c.source
        original = team_batches.open_batch(self.files[0], source.local, source.receiver.receiver)
        fork = dict(original, events=[dict(original["events"][0], total=9)])
        file = self.c.root / "separate" / "alternate.json"
        file.parent.mkdir()
        file.write_bytes(source.receiver.seal(fork))

        def arrive():
            team_batches.command(self.c.receiver, source.grant, self.c.key[1], file=file)

        self.arrive = arrive
        self.assertEqual(self.run_wait("--timeout", "21")["status"], "conflict")
        self.assertEqual(self.sleeps, [10])

    def test_gap_from_another_receiver_does_not_allow_pickup(self):
        self.drop(1)
        other = self.c.root / "separate" / "alternate.json"
        other.parent.mkdir()
        other.write_bytes(self.files[2])
        self.arrive = lambda: team_batches.command(
            self.c.receiver, self.c.source.grant, self.c.key[1], file=other
        )
        result = self.run_wait("--timeout", "21", code=self.codes[1])
        self.assertEqual((result["status"], result["last_status"]), ("timeout", "gap"))

    def test_other_route_cannot_clear_a_partial_or_offline_folder(self):
        partial = self.folder / "progress-partial.json"
        partial.write_bytes(b"incomplete")
        other = self.c.root / "other-route"
        other.mkdir()
        self.drop(1, other)

        def arrive():
            if len(self.sleeps) == 1:
                team_batches.command(self.c.receiver, self.c.source.grant, self.c.key[1], folder=[other])

        self.arrive = arrive
        result = self.run_wait("--timeout", "21", code=self.codes[0])
        self.assertEqual((result["status"], result["last_status"]), ("timeout", "review"))
        partial.unlink()
        self.west.rmdir()
        self.assertEqual(self.run_wait("--timeout", "1", code=self.codes[0])["last_status"], "offline")

    def test_follow_reports_external_advance_without_crediting_its_own_scan(self):
        self.drop(1)
        c = self.c
        watch = team_batches.follow(c.receiver, c.source.grant, c.key[1], self.folder, 1)
        self.assertEqual(next(watch)["cursor"], 1)
        self.drop(2, self.west)
        team_batches.command(c.receiver, c.source.grant, c.key[1], folder=[self.west])
        updated = next(watch)
        self.assertEqual((updated["cursor"], updated["advanced"]), (2, 0))
        self.assertEqual(self.sleeps, [1])
        watch.close()

    def test_timeout_respects_budget_and_skips_unchanged_scans(self):
        self.drop(1)
        with patch.object(team_batches, "scan", wraps=team_batches.scan) as scan:
            result = self.run_wait("--timeout", "21")
            self.assertEqual(scan.call_count, 1)
        self.assertEqual(self.sleeps, [10, 10, 1])
        self.assertEqual(
            (result["status"], result["last_status"], result["elapsed_ms"]), ("timeout", "behind", 21000)
        )
        self.assertEqual(self.c.compare("receiver")["position"], 1)
        self.drop(3)
        self.assertIn("gap", self.run_wait("--timeout", "1", text=True))
        self.drop(2)
        partial = self.folder / "progress-other.json"
        partial.write_bytes(b"incomplete")
        self.assertEqual(self.run_wait("--timeout", "1")["last_status"], "review")
        partial.unlink()
        self.assertEqual(self.run_wait(success=True)["elapsed_ms"], 0)

    def test_offline_and_retirement(self):
        self.west.rmdir()
        self.assertEqual(self.run_wait("--timeout", "1")["last_status"], "offline")

        def retire():
            args = (self.c.receiver, "pilot", self.c.source.local["public_key"])
            team_checkpoints.retire(*args, team_checkpoints.retire(*args, None)["confirmation"])

        self.arrive = retire
        self.assertEqual(self.run_wait()["status"], "retired")

    def test_codes_and_grant_changes(self):
        self.drop(1)
        code = self.codes[0]
        for bad in ("invalid", code.replace("-p-", "-r-"), code.replace("-1-", "-2-")):
            with self.assertRaises(Error):
                self.run_wait(code=bad)
        self.assertEqual(self.c.compare("receiver")["status"], "empty")
        self.assertEqual(
            self.run_wait(code=code[:-1] + ("a" if code[-1] != "a" else "b"))["status"], "different"
        )
        self.drop(2)
        self.assertEqual(self.run_wait(code=code)["status"], "ahead")
        self.arrive = lambda: self.c.source.authorize(epoch=2)
        with self.assertRaisesRegex(Error, "Handoff stopped"):
            self.run_wait()

    def test_conflict_stops_before_pickup(self):
        self.drop(1)
        t = self.c.source
        original = team_batches.open_batch(self.files[0], t.local, t.receiver.receiver)
        fork = dict(original, events=[dict(original["events"][0], total=9)])
        (self.west / "progress-fork.json").write_bytes(t.receiver.seal(fork))
        self.assertEqual(self.run_wait(code=self.codes[0])["status"], "conflict")
        self.assertEqual(self.sleeps, [])

    def test_expired_grant_even_while_offline(self):
        self.west.rmdir()
        self.arrive = lambda: setattr(self, "time", lambda: self.c.source.local["expires"] + 1)
        self.assertEqual(self.run_wait()["status"], "suspended")

    def test_offline_folder_returns(self):
        self.west.rmdir()
        self.drop(1)
        self.arrive = lambda: self.west.mkdir()
        self.assertEqual(self.run_wait(code=self.codes[0], success=True)["elapsed_ms"], 10000)

    def test_expired_time_budget_during_scan(self):
        self.drop(1)
        original = team_batches.scan

        def delayed(*args):
            self.tick += 4
            return original(*args)

        with patch.object(team_batches, "scan", side_effect=delayed):
            result = self.run_wait("--timeout", "3", code=self.codes[0])
        self.assertEqual((result["status"], result["elapsed_ms"]), ("timeout", 4000))
        self.assertEqual(result["last_status"], "late-match")

    def test_authority_errors_do_not_echo_paths_or_contents(self):
        c = self.c
        args = [
            "dailies",
            "team-receive",
            *c.grant,
            *c.key,
            "--folder",
            str(self.folder),
            "--until",
            self.codes[-1],
            "--json",
        ]
        self.drop(1)
        for content in (None, b"private-marker: [", b"\xff"):
            c.source.authorize()

            def change_grant(content=content):
                if content is None:
                    c.source.grant.unlink()
                else:
                    c.source.grant.write_bytes(content)

            if content is None:
                self.arrive = change_grant
            else:
                change_grant()
            with (
                self.subTest(content=content),
                patch.dict(os.environ, DAILIES_DB=str(c.receiver)),
                patch.object(sys, "argv", args),
                redirect_stdout(io.StringIO()) as out,
                redirect_stderr(io.StringIO()) as err,
                self.assertRaises(SystemExit) as stopped,
            ):
                cli.entrypoint()
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(err.getvalue(), "")
            self.assertEqual(
                str(stopped.exception.code),
                "dailies: Handoff stopped. Verify the publisher code, grant, recipient key, vault and exchange folders before retrying.",
            )

    def test_bad_limits_and_routes(self):
        for args in (("--interval", "0"), ("--timeout", "0"), ("--timeout", "3601")):
            with self.assertRaises(Error):
                self.run_wait(*args)
        for args in (("--timeout", "10"), ("--until", self.codes[0]), ("--pipe", "--until", self.codes[0])):
            with self.assertRaises(Error):
                cli.main(["team-receive", *self.c.grant, *self.c.key, *args])
