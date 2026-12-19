"""Offline publisher grant reconciliation, including partial inventories."""

import errno
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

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


class Snapshot(unittest.TestCase):
    """Inspection must never create sidecars beside the live publisher store."""

    def setUp(self):
        t = self.t = test_team_outbox.Outbox()
        self.addCleanup(t.doCleanups)
        t.setUp()
        t.send()
        t.conn.close()
        self.listing = lambda: sorted(p.name for p in t.root.iterdir())

    def record(self, db, name, **changes):
        grant = dict(self.t.local, stream=str(uuid.uuid4()), **changes)
        path = self.t.root / name
        path.write_text(json.dumps(grant))
        db.execute(
            "INSERT INTO progress_grants VALUES (?,?,?)",
            (team_batches.contract(grant), grant["epoch"], team.digest(grant)),
        )
        db.commit()
        return path

    def inspect(self, *files):
        args = ["team-grant", "inventory", "--recipient-id", self.t.local["recipient"], "--json"]
        for file in files:
            args.extend(["--grant", str(file)])
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(args), 0)
        return json.loads(out.getvalue())

    def test_closed_checkpointed_store_gains_no_sidecars(self):
        t = self.t
        with closing(sqlite3.connect(t.db)) as db:
            extra = self.record(db, "extra.yaml")
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.assertFalse((t.root / "publisher.db-wal").exists() or (t.root / "publisher.db-shm").exists())
        before, names = t.db.read_bytes(), self.listing()
        result = self.inspect(t.grant, extra)
        self.assertEqual((result["recorded"], result["unaccounted"], result["status"]), (2, 0, "accounted"))
        self.assertEqual([item["file"] for item in result["items"]], [1, 2])
        self.assertEqual(t.db.read_bytes(), before)
        self.assertEqual(self.listing(), names)
        self.assertFalse(list(Path(tempfile.gettempdir()).glob("dailies-inventory-*")))

    def test_active_store_reflects_committed_wal_without_changing_it(self):
        t = self.t
        with closing(sqlite3.connect(t.db)) as db:
            db.execute("PRAGMA wal_autocheckpoint=0")
            extra = self.record(db, "extra.yaml")
            self.assertGreater((t.root / "publisher.db-wal").stat().st_size, 0)
            before = t.db.read_bytes()
            wal = (t.root / "publisher.db-wal").read_bytes()
            names = self.listing()
            result = self.inspect(t.grant, extra)
            self.assertEqual((result["recorded"], result["status"]), (2, "accounted"))
            self.assertEqual(t.db.read_bytes(), before)
            self.assertEqual((t.root / "publisher.db-wal").read_bytes(), wal)
            self.assertEqual(self.listing(), names)

    def rollback_mode(self, mode):
        with closing(sqlite3.connect(self.t.db)) as db:
            self.assertEqual(db.execute(f"PRAGMA journal_mode={mode}").fetchone()[0], mode.lower())

    def refused(self, *files):
        args = ["team-grant", "inventory", "--recipient-id", self.t.local["recipient"], "--json"]
        for file in files:
            args.extend(["--grant", str(file)])
        with (
            redirect_stdout(io.StringIO()) as out,
            self.assertRaisesRegex(Error, "active write"),
        ):
            cli.main(args)
        self.assertEqual(out.getvalue(), "")

    def test_rollback_journal_writer_with_spilled_pages_is_refused_then_recovers(self):
        t = self.t
        self.rollback_mode("DELETE")
        committed = self.inspect(t.grant)
        writer = sqlite3.connect(t.db, isolation_level=None)
        self.addCleanup(writer.close)
        writer.execute("PRAGMA cache_size=1")
        writer.execute("PRAGMA cache_spill=1")
        writer.execute("BEGIN")
        extra = t.root / "extra.yaml"
        grant = dict(t.local, stream=str(uuid.uuid4()))
        extra.write_text(json.dumps(grant))
        writer.execute(
            "INSERT INTO progress_grants VALUES (?,?,?)",
            (team_batches.contract(grant), grant["epoch"], team.digest(grant)),
        )
        writer.execute("CREATE TABLE spill(value BLOB)")
        for _ in range(64):
            writer.execute("INSERT INTO spill VALUES (zeroblob(8192))")
        journal = t.root / "publisher.db-journal"
        self.assertGreater(journal.stat().st_size, 0)
        before, names = t.db.read_bytes(), self.listing()
        self.refused(t.grant, extra)
        self.refused(t.grant)
        self.assertEqual(t.db.read_bytes(), before)
        self.assertEqual(self.listing(), names)
        self.assertFalse(list(Path(tempfile.gettempdir()).glob("dailies-inventory-*")))
        writer.execute("ROLLBACK")
        self.assertEqual(self.inspect(t.grant), committed)
        self.assertEqual(self.inspect(t.grant, extra)["unmatched_files"], [2])

    def test_any_journal_sidecar_is_refused_without_touching_the_source(self):
        t = self.t
        before, names = t.db.read_bytes(), self.listing()
        for create in (lambda p: p.write_bytes(b""), lambda p: p.write_bytes(bytes(512))):
            journal = t.root / "publisher.db-journal"
            create(journal)
            names = self.listing()
            self.refused(t.grant)
            self.assertEqual((t.db.read_bytes(), self.listing()), (before, names))
            journal.unlink()
        journal.mkdir()
        with self.assertRaisesRegex(Error, "regular publisher"):
            team_inventory.inventory(t.db, t.local["recipient"], [t.grant])
        journal.rmdir()
        self.assertEqual(self.inspect(t.grant)["status"], "accounted")

    def test_journal_appearing_during_the_copy_is_refused(self):
        t = self.t
        journal = t.root / "publisher.db-journal"
        real = shutil.copyfile

        def copyfile(source, target):
            journal.write_bytes(b"x")
            return real(source, target)

        with (
            patch.object(team_inventory.shutil, "copyfile", copyfile),
            self.assertRaisesRegex(Error, "active write"),
        ):
            team_inventory.inventory(t.db, t.local["recipient"], [t.grant])
        self.assertFalse(list(Path(tempfile.gettempdir()).glob("dailies-inventory-*")))

    def test_refusals_through_the_command_line(self):
        t = self.t
        base = ["team-grant", "inventory", "--recipient-id", t.local["recipient"], "--grant"]
        bad = t.root / "bad.yaml"
        for data in (b"Private task: [", b"X" * (team.MAX_TRUST + 1)):
            bad.write_bytes(data)
            with (
                patch.object(sys, "argv", ["dailies", *base, str(bad)]),
                redirect_stdout(io.StringIO()) as out,
                self.assertRaises(SystemExit) as exit,
            ):
                cli.entrypoint()
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(
                exit.exception.code, "dailies: Check grant file 1. Select a readable local grant YAML file."
            )
        many = [*base[:-1], *["--grant", str(bad)] * 1025]
        with (
            patch.object(sys, "argv", ["dailies", *many]),
            redirect_stdout(io.StringIO()) as out,
            self.assertRaises(SystemExit) as exit,
        ):
            cli.entrypoint()
        self.assertEqual(out.getvalue(), "")
        self.assertIn("1024", str(exit.exception.code))

    def test_store_changing_during_the_copy_is_refused(self):
        t = self.t
        counter = iter(range(100))
        changing = type("Info", (), {"st_size": 1, "st_ino": 1})

        def lstat(path):
            if path.name.endswith("-journal"):
                return None
            return type("Info", (changing,), {"st_mtime_ns": next(counter)})

        with patch.object(team_inventory, "_lstat", lstat), self.assertRaisesRegex(Error, "changed during"):
            team_inventory.inventory(t.db, t.local["recipient"], [t.grant])
        self.assertFalse(list(Path(tempfile.gettempdir()).glob("dailies-inventory-*")))

    def entrypoint(self):
        args = ["dailies", "team-grant", "inventory", "--recipient-id", self.t.local["recipient"]]
        args.extend(["--json", "--grant", str(self.t.grant)])
        with (
            patch.object(sys, "argv", args),
            redirect_stdout(io.StringIO()) as out,
            self.assertRaises(SystemExit) as exit,
        ):
            cli.entrypoint()
        return out.getvalue(), str(exit.exception.code)

    def wal_store(self):
        db = sqlite3.connect(self.t.db)
        self.addCleanup(db.close)
        db.execute("PRAGMA wal_autocheckpoint=0")
        self.record(db, "extra.yaml")
        self.assertGreater((self.t.root / "publisher.db-wal").stat().st_size, 0)

    def test_sidecar_vanishing_before_the_copy_retries_then_gives_a_path_free_refusal(self):
        self.wal_store()
        real = shutil.copyfile

        def vanish(source, target):
            if str(source).endswith("-wal"):
                raise FileNotFoundError(2, "gone", str(source))
            return real(source, target)

        with patch.object(team_inventory.shutil, "copyfile", vanish):
            out, message = self.entrypoint()
        self.assertEqual(out, "")
        self.assertEqual(message, "dailies: Publisher workspace changed during inspection. Try again.")
        self.assertNotIn(str(self.t.root), message)

    def test_sidecar_vanishing_once_recovers_on_the_next_attempt(self):
        self.wal_store()
        extra = self.t.root / "extra.yaml"
        real = shutil.copyfile
        calls = []

        def vanish_once(source, target):
            if str(source).endswith("-wal") and not calls:
                calls.append(source)
                raise FileNotFoundError(2, "gone", str(source))
            return real(source, target)

        with patch.object(team_inventory.shutil, "copyfile", vanish_once):
            result = self.inspect(self.t.grant, extra)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["status"], "accounted")

    def test_unreadable_store_gives_a_path_free_refusal(self):
        def deny(source, target):
            raise PermissionError(13, "denied", str(source))

        with patch.object(team_inventory.shutil, "copyfile", deny):
            out, message = self.entrypoint()
        self.assertEqual(out, "")
        self.assertEqual(
            message, "dailies: Publisher workspace could not be read. Check its permissions and try again."
        )
        self.assertNotIn(str(self.t.root), message)
        self.assertFalse(list(Path(tempfile.gettempdir()).glob("dailies-inventory-*")))

    def assert_path_free(self, out, message, *paths):
        self.assertEqual(out, "")
        for text in (out, message):
            for path in (str(self.t.root), "/private/sentinel", *paths):
                self.assertNotIn(path, text)
            self.assertNotIn("Traceback", text)

    def test_root_path_is_refused_without_a_path_or_traceback(self):
        for name in ("/", "."):
            with patch.dict("os.environ", DAILIES_DB=name):
                out, message = self.entrypoint()
            self.assertEqual(message, "dailies: Select a local publishing workspace file.")
            self.assert_path_free(out, message)

    def test_unexpandable_store_user_is_refused_without_a_path_or_traceback(self):
        home = str(Path.home())
        before = (self.listing(), (self.t.root / "publisher.db").read_bytes(), sorted(Path.cwd().iterdir()))
        for name in ("~dailies-no-such-user-587/db", "~dailies-no-such-user-587"):
            for _ in range(2):
                with patch.dict("os.environ", DAILIES_DB=name):
                    out, message = self.entrypoint()
                self.assertEqual(message, "dailies: Select a local publishing workspace file.")
                self.assert_path_free(out, message, home, "dailies-no-such-user-587", ".py")
        self.assertFalse(list(Path(tempfile.gettempdir()).glob("dailies-inventory-*")))
        after = (self.listing(), (self.t.root / "publisher.db").read_bytes(), sorted(Path.cwd().iterdir()))
        self.assertEqual(before, after)

    def test_unexpandable_store_user_is_refused_in_text_mode(self):
        args = ["dailies", "team-grant", "inventory", "--recipient-id", self.t.local["recipient"]]
        args.extend(["--grant", str(self.t.grant)])
        with (
            patch.dict("os.environ", DAILIES_DB="~dailies-no-such-user-587/db"),
            patch.object(sys, "argv", args),
            redirect_stdout(io.StringIO()) as out,
            self.assertRaises(SystemExit) as exit,
        ):
            cli.entrypoint()
        message = str(exit.exception.code)
        self.assertEqual(message, "dailies: Select a local publishing workspace file.")
        self.assert_path_free(out.getvalue(), message, "dailies-no-such-user-587")

    def test_unexpandable_grant_user_is_refused_without_a_path_or_traceback(self):
        args = ["dailies", "team-grant", "inventory", "--recipient-id", self.t.local["recipient"]]
        args.extend(["--json", "--grant", "~dailies-no-such-user-587/g.yaml"])
        with (
            patch.object(sys, "argv", args),
            redirect_stdout(io.StringIO()) as out,
            self.assertRaises(SystemExit) as exit,
        ):
            cli.entrypoint()
        message = str(exit.exception.code)
        self.assertEqual(message, "dailies: Check grant file 1. Select a readable local grant YAML file.")
        self.assert_path_free(out.getvalue(), message, "dailies-no-such-user-587")

    def test_scratch_directory_creation_failure_is_path_free(self):
        def fail(**_):
            raise OSError(28, "No space left", "/private/sentinel/dailies-inventory-x")

        with patch.object(team_inventory.tempfile, "TemporaryDirectory", fail):
            out, message = self.entrypoint()
        self.assertEqual(message, f"dailies: {team_inventory.UNREADABLE}")
        self.assert_path_free(out, message)

    def test_scratch_directory_cleanup_failure_is_path_free(self):
        real = tempfile.TemporaryDirectory

        class Leaky(real):
            def __exit__(self, *details):
                super().__exit__(*details)
                raise OSError(16, "Busy", "/private/sentinel/dailies-inventory-x")

        with patch.object(team_inventory.tempfile, "TemporaryDirectory", Leaky):
            out, message = self.entrypoint()
        self.assertEqual(message, f"dailies: {team_inventory.UNREADABLE}")
        self.assert_path_free(out, message)

    def test_unexpected_value_and_database_errors_are_path_free(self):
        for failure in (ValueError("/private/sentinel/x"), sqlite3.DatabaseError("/private/sentinel/x")):
            with patch.object(team_inventory, "Store", side_effect=failure):
                out, message = self.entrypoint()
            self.assertEqual(message, f"dailies: {team_inventory.UNREADABLE}")
            self.assert_path_free(out, message)


class TempPlacement(unittest.TestCase):
    """The scratch snapshot must never be made in or below the publisher folder."""

    entrypoint = Snapshot.entrypoint
    assert_path_free = Snapshot.assert_path_free

    def setUp(self):
        t = self.t = test_team_outbox.Outbox()
        self.addCleanup(t.doCleanups)
        t.setUp()
        t.send()
        t.conn.close()
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch, True)

    def state(self, folder):
        entries = sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in folder.rglob("*"))
        return entries, folder.stat().st_mtime_ns

    def command(self, as_json=True):
        args = ["dailies", "team-grant", "inventory", "--recipient-id", self.t.local["recipient"]]
        args.extend(["--json"] if as_json else [])
        args.extend(["--grant", str(self.t.grant)])
        with (
            patch.object(sys, "argv", args),
            redirect_stdout(io.StringIO()) as out,
            redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as exit,
        ):
            cli.entrypoint()
        self.assertEqual(err.getvalue(), "")
        return out.getvalue(), str(exit.exception.code)

    def run_in(self, temp, as_json=True, **env):
        before = self.state(self.t.root)
        with (
            patch.object(tempfile, "tempdir", None if env else str(temp)),
            patch.dict("os.environ", env),
            patch.object(shutil, "copyfile", wraps=shutil.copyfile) as copy,
        ):
            out, message = self.command(as_json)
        return out, message, copy, before

    def assert_refused(self, temp, as_json=True, **env):
        out, message, copy, before = self.run_in(temp, as_json, **env)
        self.assertEqual(message, f"dailies: {team_inventory.OUTSIDE}")
        self.assert_path_free(out, message, str(temp))
        copy.assert_not_called()
        self.assertEqual(self.state(self.t.root), before)
        self.assertFalse(list(self.t.root.rglob("dailies-inventory-*")))

    def test_temp_folder_is_the_publisher_folder(self):
        self.assert_refused(self.t.root)

    def test_temp_folder_in_text_mode_is_refused_the_same_way(self):
        self.assert_refused(self.t.root, as_json=False)

    def test_temp_folder_below_the_publisher_folder(self):
        deeper = self.t.root / "sub" / "deeper"
        deeper.mkdir(parents=True)
        self.assert_refused(deeper)

    def test_temp_folder_that_is_a_symlink_to_the_publisher_folder(self):
        link = self.scratch / "link"
        try:
            link.symlink_to(self.t.root, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unsupported")
        self.assert_refused(link)

    def test_temp_folder_spelled_with_dot_dot(self):
        (self.t.root / "sub").mkdir()
        self.assert_refused(self.t.root / "sub" / "..")

    def test_temp_folder_with_different_letter_case(self):
        swapped = self.t.root.parent / self.t.root.name.swapcase()
        if not swapped.exists():
            self.skipTest("case-sensitive file system")
        self.assert_refused(swapped)

    def test_temp_environment_variables_are_refused_without_writing(self):
        deeper = self.t.root / "sub"
        deeper.mkdir()
        for key in ("TMPDIR", "TEMP", "TMP"):
            for folder in (self.t.root, deeper):
                with self.subTest(key=key, folder=folder.name):
                    self.assert_refused(folder, **{"TMPDIR": "", "TEMP": "", "TMP": "", key: str(folder)})

    def test_platform_default_and_working_folder_are_refused_without_writing(self):
        real = os.path.isdir
        blank = {"TMPDIR": "", "TEMP": "", "TMP": ""}
        with (
            patch.object(team_inventory.os, "getcwd", return_value=str(self.t.root)),
            patch.object(team_inventory.os.path, "isdir", lambda p: real(p) and p == str(self.t.root)),
        ):
            self.assert_refused(self.t.root, **blank)

    def test_a_fresh_process_refuses_before_writing_to_the_publisher_folder(self):
        deeper = self.t.root / "sub"
        deeper.mkdir()
        args = [sys.executable, "-m", "dailies", "team-grant", "inventory", "--recipient-id"]
        args.extend([self.t.local["recipient"], "--json", "--grant", str(self.t.grant)])
        for folder in (self.t.root, deeper):
            before = self.state(self.t.root)
            env = {**os.environ, "TMPDIR": str(folder), "TEMP": "", "TMP": ""}
            run = subprocess.run(args, env=env, capture_output=True, text=True, check=False)
            self.assertEqual((run.returncode, run.stdout), (1, ""))
            self.assertEqual(run.stderr, f"dailies: {team_inventory.OUTSIDE}\n")
            self.assertEqual(self.state(self.t.root), before)

    def test_first_unusable_candidate_falls_through_to_the_next(self):
        baseline, _ = self.command()
        gone = str(self.scratch / "missing")
        with patch.object(tempfile, "tempdir", None), patch.dict("os.environ", {"TMPDIR": gone}):
            self.assertEqual(self.command(), (baseline, "0"))
        with (
            patch.object(tempfile, "tempdir", None),
            patch.object(team_inventory, "_temp_candidates", return_value=[]),
        ):
            out, message = self.command()
        self.assertEqual(message, f"dailies: {team_inventory.UNREADABLE}")
        self.assert_path_free(out, message)

    def test_windows_candidates_follow_the_tempfile_order(self):
        blank = {"TMPDIR": "", "TEMP": "", "TMP": "", "SYSTEMROOT": "S:\\Win"}
        with (
            patch.object(tempfile, "tempdir", None),
            patch.dict("os.environ", blank),
            patch.object(team_inventory.os.path, "expanduser", lambda p: p.replace("~", "U:\\me")),
            patch.object(
                team_inventory.os.path, "expandvars", lambda p: p.replace("%SYSTEMROOT%", "S:\\Win")
            ),
            patch.object(team_inventory.os.path, "abspath", lambda p: p),
            patch.object(team_inventory.os, "getcwd", return_value="W:\\cwd"),
        ):
            names = team_inventory._temp_candidates(windows=True)
        self.assertEqual(
            names,
            [
                "U:\\me\\AppData\\Local\\Temp",
                "S:\\Win\\Temp",
                "C:\\TEMP",
                "C:\\TMP",
                "\\TEMP",
                "\\TMP",
                "W:\\cwd",
            ],
        )

    def test_profile_temp_folder_is_used_when_the_working_folder_is_the_publisher_folder(self):
        baseline, _ = self.command()
        usable = str(self.scratch)
        candidates = [usable, str(self.t.root)]
        with (
            patch.object(tempfile, "tempdir", None),
            patch.object(team_inventory, "_temp_candidates", return_value=candidates),
        ):
            self.assertEqual(self.command(), (baseline, "0"))
        self.assertFalse(list(self.scratch.iterdir()))

    def test_allocation_failure_falls_through_to_the_next_outside_candidate(self):
        baseline, _ = self.command()
        full = self.scratch / "full"
        full.mkdir()
        spare = self.scratch / "spare"
        spare.mkdir()
        real = tempfile.TemporaryDirectory
        seen = []

        def allocate(*args, dir=None, **options):
            seen.append(dir)
            if dir == str(full):
                raise OSError(errno.ENOSPC, "No space", "/private/sentinel")
            return real(*args, dir=dir, **options)

        with (
            patch.object(tempfile, "tempdir", None),
            patch.object(team_inventory, "_temp_candidates", return_value=[str(full), str(spare)]),
            patch.object(team_inventory.tempfile, "TemporaryDirectory", allocate),
        ):
            self.assertEqual(self.command(), (baseline, "0"))
        self.assertEqual(seen, [str(full), str(spare)])
        self.assertFalse(list(spare.iterdir()))
        self.assertFalse(list(full.iterdir()))

    def test_allocation_failure_then_candidate_inside_the_publisher_folder_is_refused(self):
        full = self.scratch / "full"
        full.mkdir()
        before = self.state(self.t.root)

        def allocate(*args, **options):
            raise OSError(errno.ENOSPC, "No space", "/private/sentinel")

        with (
            patch.object(tempfile, "tempdir", None),
            patch.object(team_inventory, "_temp_candidates", return_value=[str(full), str(self.t.root)]),
            patch.object(team_inventory.tempfile, "TemporaryDirectory", allocate),
        ):
            out, message = self.command()
        self.assertEqual(message, f"dailies: {team_inventory.OUTSIDE}")
        self.assert_path_free(out, message)
        self.assertEqual(self.state(self.t.root), before)

    def test_allocation_failure_everywhere_is_a_path_free_refusal(self):
        def allocate(*args, **options):
            raise OSError(errno.ENOSPC, "No space", "/private/sentinel")

        with (
            patch.object(tempfile, "tempdir", None),
            patch.object(team_inventory, "_temp_candidates", return_value=[str(self.scratch)]),
            patch.object(team_inventory.tempfile, "TemporaryDirectory", allocate),
        ):
            out, message = self.command()
        self.assertEqual(message, f"dailies: {team_inventory.UNREADABLE}")
        self.assert_path_free(out, message)

    def test_a_removed_working_folder_keeps_an_absolute_temp_override(self):
        baseline, _ = self.command()
        copies = []
        real = shutil.copyfile

        def spy(source, target):
            copies.append(Path(target).parent.parent)
            return real(source, target)

        with (
            patch.object(tempfile, "tempdir", None),
            patch.dict("os.environ", {"TMPDIR": str(self.scratch)}),
            patch.object(team_inventory.os, "getcwd", side_effect=FileNotFoundError("/private/sentinel")),
            patch.object(shutil, "copyfile", spy),
        ):
            self.assertEqual(self.command(), (baseline, "0"))
        self.assertEqual(copies, [self.scratch])
        self.assertFalse(list(self.scratch.iterdir()))

    def test_temp_folder_outside_gives_the_normal_result_and_leaves_no_residue(self):
        baseline, _ = self.command()
        copies = []
        real = shutil.copyfile

        def spy(source, target):
            copies.append(Path(target).parent.parent)
            self.assertEqual(Path(target).parent.parent, self.scratch)
            return real(source, target)

        state = self.state(self.t.root)
        self.assert_refused(self.t.root)
        outputs = []
        for _ in range(2):
            with (
                patch.object(tempfile, "tempdir", str(self.scratch)),
                patch.object(shutil, "copyfile", spy),
            ):
                outputs.append(self.command())
            self.assertFalse(list(self.scratch.iterdir()))
            self.assertEqual(self.state(self.t.root), state)
        self.assertEqual(outputs, [(baseline, "0")] * 2)
        self.assertEqual(copies, [self.scratch] * 2)
        self.assertFalse(list(self.t.root.rglob("dailies-inventory-*")))

    def test_publisher_folder_inside_the_temp_folder_is_allowed(self):
        out, message, _, _ = self.run_in(self.t.root.parent)
        self.assertEqual(message, "0")
        self.assertIn("dailies.team-grant-inventory.v1", out)

    def test_missing_publisher_folder_keeps_its_own_refusal(self):
        with patch.dict("os.environ", DAILIES_DB=str(self.scratch / "gone" / "publisher.db")):
            out, message = self.command()
        self.assertEqual(message, "dailies: Select an existing publishing workspace.")
        self.assert_path_free(out, message)

    def test_store_refusals_win_over_an_overlapping_temp_folder(self):
        db = Path(self.t.db)
        cases = {}
        absent = self.t.root / "absent.db"
        cases["Select an existing publishing workspace."] = absent
        folder = self.t.root / "folder.db"
        folder.mkdir()
        cases["Select a regular publisher workspace file."] = folder
        journal = self.t.root / "journal.db"
        shutil.copyfile(db, journal)
        Path(str(journal) + "-journal").write_bytes(b"x")
        cases[team_inventory.ACTIVE] = journal
        for expected, store in cases.items():
            with self.subTest(expected=expected):
                before = self.state(self.t.root)
                with (
                    patch.dict("os.environ", DAILIES_DB=str(store)),
                    patch.object(tempfile, "tempdir", str(self.t.root)),
                    patch.object(team_inventory.tempfile, "TemporaryDirectory") as scratch,
                    patch.object(shutil, "copyfile") as copy,
                ):
                    out, message = self.command()
                self.assertEqual(message, f"dailies: {expected}")
                self.assert_path_free(out, message)
                scratch.assert_not_called()
                copy.assert_not_called()
                self.assertEqual(self.state(self.t.root), before)

    def test_unreadable_temp_ancestor_is_a_path_free_refusal(self):
        real = os.stat
        denied = str(self.scratch.resolve().parent)

        def deny(path, *args, **options):
            if str(path) == denied:
                raise PermissionError(13, "Denied", "/private/sentinel")
            return real(path, *args, **options)

        with patch.object(tempfile, "tempdir", str(self.scratch)), patch.object(os, "stat", deny):
            out, message = self.command()
        self.assertEqual(message, f"dailies: {team_inventory.UNREADABLE}")
        self.assert_path_free(out, message)
