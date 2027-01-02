"""Backups that nobody else can open, and a restore that matches the original."""

import http.server
import io
import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
import threading
import time
import unittest
from contextlib import closing, redirect_stdout
from functools import cached_property
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit
from xml.sax.saxutils import escape

from dailies.tracker import Error

try:
    import boto3
    from botocore.config import Config

    from dailies.server import backups, cli, serve, settings, sqlite_backups, sqlite_chain
    from dailies.server.access import Access, Refused
    from dailies.server.roles import Role
    from dailies.server.sqlite_projects import Projects
    from dailies.server.sqlite_store import SqliteStore
    from tests.server_kit import OWNER, Server
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

SECRET = "Quiet launch of the blue widget"


class Home(unittest.TestCase):
    def setUp(self):
        self.away = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "drive"
        self.away.mkdir()
        self.server = Server(self, backups__to=str(self.away), backups__key_file="secrets/backup")
        self.settings = self.server.settings
        backups.new_key(self.settings.backup_key)
        self.access = self.server.access(self)
        self.olive = self.access.act_as(OWNER)
        self.work = Projects(self.access, self.settings.folder)
        for name in ("Portal", "Field"):
            self.work.add(self.olive, name)
            self.work.call(self.olive, name, "create_issue", dict(key="A-1", title=SECRET, tasks=["One"]))
        self.access.set_role(self.olive, "dana@example.com", "Portal", Role.MEMBER, "Dana")
        self.key, self.secret = self.access.add_key(self.olive, "laptop", ["Portal"])
        self.backups = backups.Backups(self.settings, clock=self.server.clock)

    def moved(self, **changes):
        """Return settings for a new, empty server with the same key and place."""
        names = dict(storage__folder=str(self.server.home / "new")) | changes
        given = {"backups.to": str(self.away), "backups.key_file": "secrets/backup"}
        given |= {name.replace("__", "."): value for name, value in names.items()}
        return settings.load(
            self.server.home / "settings.toml",
            {settings.BY_NAME[name].variable: value for name, value in given.items()},
        )

    def rows(self, path: Path) -> dict:
        with closing(sqlite3.connect(path)) as db:
            tables = [
                row[0]
                for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
            ]
            return {table: sorted(map(repr, db.execute(f'SELECT * FROM "{table}"'))) for table in tables}


class Restoring(Home):
    def test_a_restored_server_matches_the_original(self):
        browser = self.server.browser()
        browser.sign_in(OWNER, 1, invite=self.server.invite(self, OWNER))
        self.access.log(self.olive, 1)
        before = {path.name: self.rows(path) for path in self.settings.folder.rglob("*.db")}
        made = self.backups.make()
        self.assertEqual([path.name for path in self.away.iterdir()], [made.name])
        fresh = self.moved()
        name, contents = backups.Backups(fresh, clock=self.server.clock).restore(None)
        self.assertEqual((name, len(contents.names)), (made.name, 3))
        after = {path.name: self.rows(path) for path in fresh.folder.rglob("*.db")}
        self.assertEqual(before.keys(), after.keys())
        old, new = before.pop("access.db"), after.pop("access.db")
        self.assertEqual(before, after)
        for table in ("people", "projects", "roles", "key_projects", "accounts", "passkeys", "settings"):
            self.assertEqual(old[table], new[table], table)
        self.assertTrue(old["sessions"])
        self.assertEqual([new[table] for table in ("sessions", "invites", "flows")], [[], [], []])
        self.assertEqual([row for row in new["activity"] if row in old["activity"]], old["activity"])
        self.assertEqual(len(new["activity"]), len(old["activity"]) + 3)  # The restore and two projects.
        for path in fresh.folder.rglob("*"):
            self.assertEqual(path.stat().st_mode & 0o077, 0, path)
        with closing(SqliteStore(fresh.folder / "access.db")) as store:
            access = Access(store, via="test", clock=self.server.clock)
            olive = access.act_as(OWNER)
            access.verify_log(olive)
            shown = Projects(access, fresh.folder).call(olive, "Portal", "show_issue", dict(issue="A-1"))
            self.assertEqual(shown["title"], SECRET)
            with self.assertRaises(Refused):
                access.use_key(self.secret)

    def test_a_server_without_projects(self):
        self.server = Server(self, backups__to=str(self.away), backups__key_file="secrets/backup")
        backups.new_key(self.server.settings.backup_key)
        backups.Backups(self.server.settings).make()
        fresh = self.moved()
        self.assertEqual(backups.Backups(fresh).restore(None)[1].names, ["access.db"])
        self.assertEqual(sorted(path.name for path in fresh.folder.iterdir()), ["access.db", "projects"])

    def test_keys_can_be_kept(self):
        self.backups.make()
        fresh = self.moved()
        backups.Backups(fresh, clock=self.server.clock).restore(None, keep_keys=True)
        with closing(SqliteStore(fresh.folder / "access.db")) as store:
            self.assertTrue(Access(store, via="test", clock=self.server.clock).use_key(self.secret))

    def test_a_restore_never_replaces_data(self):
        self.backups.make()
        with self.assertRaisesRegex(Error, "not empty"):
            self.backups.restore(None)

    def test_a_failed_restore_leaves_an_empty_folder(self):
        made = self.backups.make()
        path = self.away / made.name
        sealed = path.read_bytes()
        path.write_bytes(sealed[:-1] + bytes([sealed[-1] ^ 1]))  # Always a different last byte.
        fresh = self.moved()
        with self.assertRaisesRegex(Error, "damaged or was changed"):
            backups.Backups(fresh).restore(None)
        self.assertEqual(list(fresh.folder.iterdir()), [])

    def test_work_goes_on_during_a_backup(self):
        """A copy taken while others write is a state that really existed."""
        stop, count = threading.Event(), 0

        def write():
            nonlocal count
            with closing(SqliteStore(self.settings.folder / "access.db")) as store:
                access = Access(store, via="test", clock=self.server.clock)
                work, olive = Projects(access, self.settings.folder), access.act_as(OWNER)
                while not stop.is_set():
                    work.call(olive, "Portal", "add_tasks", dict(issue="A-1", tasks=[f"T{count}"]))
                    count += 1

        writer = threading.Thread(target=write)
        with patch.object(sqlite_backups, "PAGES", 5):
            writer.start()
            try:
                made = [self.backups.make() for _ in range(3)]
            finally:
                stop.set()
                writer.join()
        self.assertGreater(count, 3)
        self.assertEqual(self.backups.check(made[-1].name)[0], made[-1].name)


class Sealing(Home):
    def test_nothing_readable_leaves_the_server(self):
        made = self.backups.make()
        data = (self.away / made.name).read_bytes()
        for text in (SECRET, "Portal", OWNER, "SQLite", "about.json"):
            self.assertNotIn(text.encode(), data)
        self.assertEqual((self.away / made.name).stat().st_mode & 0o077, 0)
        self.assertEqual([path.name for path in self.settings.folder.glob(".backup*")], [])

    def test_two_backups_share_nothing(self):
        first, second = (self.away / self.backups.make().name for _ in range(2))
        start = len(backups.FORMAT) + backups.MARK
        self.assertNotEqual(first.read_bytes()[start : start + 12], second.read_bytes()[start : start + 12])

    def test_any_change_is_refused(self):
        path = self.away / self.backups.make().name
        good = path.read_bytes()
        places = (0, len(backups.FORMAT), len(backups.FORMAT) + backups.MARK, len(good) // 2, len(good) - 1)
        for place in places:
            with self.subTest(place):
                path.write_bytes(good[:place] + bytes([good[place] ^ 1]) + good[place + 1 :])
                with self.assertRaisesRegex(Error, "not a Dailies|another key|damaged"):
                    self.backups.check()
        for short in (b"", good[:40], good[:-20], good + b"x"):
            with self.subTest(len(short)):
                path.write_bytes(short)
                with self.assertRaisesRegex(Error, "not a Dailies|damaged"):
                    self.backups.check()

    def test_a_file_that_shrinks_while_it_is_read(self):
        path = self.away / self.backups.make().name

        class Shrinking(io.BytesIO):
            def read(self, size=-1):
                return super().read(size) if self.tell() < 40 else b""

        with self.assertRaisesRegex(Error, "damaged"):
            backups.unseal(Shrinking(path.read_bytes()), io.BytesIO(), self.backups.key)

    def test_another_key(self):
        self.backups.make()
        self.settings.backup_key.unlink()
        backups.new_key(self.settings.backup_key)
        with self.assertRaisesRegex(Error, "made with another key"):
            backups.Backups(self.settings).check()

    def test_the_key_file(self):
        with self.assertRaisesRegex(Error, "already exists"):
            backups.new_key(self.settings.backup_key)
        self.assertEqual(self.settings.backup_key.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(self.backups.key), 32)
        for wrong in ("hello", backups.KEY_START + "abc", backups.KEY_START + "!" * 43):
            self.settings.backup_key.write_text(wrong)
            with self.assertRaisesRegex(Error, "does not hold a Dailies backup key"):
                backups.Backups(self.settings)
        self.settings.backup_key.chmod(0o644)
        with self.assertRaisesRegex(Error, "Other accounts can read"):
            backups.Backups(self.settings)

    def test_a_published_example_of_the_cipher(self):
        """Test case 16 of the GCM specification, to know that this really is AES-256-GCM."""
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        key = bytes.fromhex("feffe9928665731c6d6a8f9467308308" * 2)
        cipher = Cipher(
            algorithms.AES256(key), modes.GCM(bytes.fromhex("cafebabefacedbaddecaf888"))
        ).encryptor()
        cipher.authenticate_additional_data(bytes.fromhex("feedfacedeadbeeffeedfacedeadbeefabaddad2"))
        text = (
            "d9313225f88406e5a55909c5aff5269a86a7a9531534f7da2e4c303d8a318a72"
            "1c3c0c95956809532fcf0e2449a6b525b16aedf5aa0de657ba637b39"
        )
        found = cipher.update(bytes.fromhex(text)) + cipher.finalize()
        self.assertEqual(found.hex()[:32], "522dc1f099567d07f47f37a32a84427d")
        self.assertEqual(cipher.tag.hex(), "76fc6ece0f4e1768cddf8853bb2d551b")

    @cached_property
    def name(self) -> str:
        return backups.file_name(self.backups.key, 1)

    def seal(self, files: dict[str, bytes], names: list[str]) -> None:
        path = self.away / self.name
        with open(path, "wb") as file:
            sealed = backups.Sealed(file, self.backups.key)
            with tarfile.open(fileobj=sealed, mode="w|gz") as archive:
                about = json.dumps(dict(made=1, version="1", files=names)).encode()
                for name, data in {"about.json": about, **files}.items():
                    row = tarfile.TarInfo(name)
                    row.size = len(data)
                    archive.addfile(row, io.BytesIO(data))
            sealed.finish()

    def test_odd_contents_are_refused(self):
        for files, names, message in (
            ({"../access.db": b""}, [], "Unknown file"),
            ({"projects/../../x.db": b""}, [], "Unknown file"),
            ({}, ["access.db"], "not complete"),
            ({"access.db": b"hello" * 500}, ["access.db"], "not a Dailies database"),
        ):
            with self.subTest(message):
                self.seal(files, names)
                with self.assertRaisesRegex(Error, message):
                    self.backups.check()
        with open(self.away / self.name, "wb") as file:
            sealed = backups.Sealed(file, self.backups.key)
            sealed.write(b"not an archive")
            sealed.finish()
        with self.assertRaisesRegex(Error, "cannot be read"):
            self.backups.check()

    def test_damaged_or_missing_databases_are_not_backed_up_silently(self):
        paths = sorted((self.settings.folder / "projects").glob("*.db"))
        with patch.object(sqlite_backups, "check") as unchecked:
            (self.settings.folder / "projects" / "notes.db").touch(mode=0o600)
            made = self.backups.make()
            unchecked.assert_called_once()
        self.assertEqual(len(self.backups.check(made.name)[1].names), 3)
        paths[0].unlink()
        with patch.object(sqlite_backups, "projects", return_value=[]):
            made = self.backups.make()
        with self.assertRaisesRegex(Error, "lacks the data"):
            self.backups.check(made.name)
        with patch.object(sqlite_backups, "_copy", side_effect=sqlite3.OperationalError):
            with self.assertRaisesRegex(Error, "could not be copied"):
                self.backups.make()
        (self.settings.folder / "access.db").write_bytes(b"hello" * 500)
        with self.assertRaisesRegex(Error, "could not be copied"):
            self.backups.make()

    def test_too_much_for_one_file(self):
        with patch.object(backups, "MOST", 100), self.assertRaisesRegex(Error, "too large"):
            self.backups.make()


class Incomplete(Home):
    def file(self, name):
        project = next(row for row in self.access.projects(self.olive) if row.name == name)
        return self.settings.folder / "projects" / f"{project.id}.db"

    def damage(self, name="Field", how="bytes"):
        path = self.file(name)
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA journal_mode=DELETE")
        data = path.read_bytes()
        if how == "bytes":
            path.write_bytes(data[:4096] + b"\xff" * 4096 + data[8192:])
        elif how == "empty":
            path.write_bytes(b"")
        else:
            path.unlink()

    def kinds(self):
        return [each.incomplete for each in self.backups.list()]

    def test_one_damaged_project_does_not_stop_the_others(self):
        for how in ("bytes", "empty", "gone"):
            with self.subTest(how):
                self.server.time += 60
                kept = self.file("Field").read_bytes()
                self.damage(how=how)
                made = self.backups.make()
                self.assertEqual((made.incomplete, made.left_out), (True, ("Field",)))
                contents = self.backups.check(made.name)[1]
                self.assertEqual([row["name"] for row in contents.left_out], ["Field"])
                self.assertEqual(len(contents.names), 2)
                self.file("Field").write_bytes(kept)
                self.file("Field").chmod(0o600)

    def test_a_file_that_cannot_be_copied_is_left_out(self):
        real, field = sqlite_backups._copy, self.file("Field")

        def busy(source, target):
            if source == field:
                raise sqlite3.OperationalError("database is locked")
            real(source, target)

        with patch.object(sqlite_backups, "_copy", busy):
            self.assertEqual(self.backups.make().left_out, ("Field",))

    def test_reading_back_still_checks_every_file(self):
        """Even if a damaged file slipped into a backup, it would not count as good."""
        self.damage()
        with patch.object(sqlite_backups, "sound", return_value=True):
            with self.assertRaisesRegex(Error, "damaged|not a Dailies database"):
                self.backups.make()
        self.assertEqual(self.backups.list(), [])

    def test_an_incomplete_backup_never_pushes_out_a_complete_one(self):
        chosen = self.moved(storage__folder=str(self.settings.folder), backups__keep="2")
        keeper = backups.Backups(chosen, clock=self.server.clock)

        def make():
            self.server.time += 60
            return keeper.make()

        complete = [make().name, make().name]
        kept = self.file("Field").read_bytes()
        self.damage()
        partial = [make().name for _ in range(3)]
        self.assertEqual([each.name for each in keeper.list()], [*complete, *partial[1:]])
        self.file("Field").write_bytes(kept)
        complete.append(make().name)
        self.assertEqual([each.name for each in keeper.list()], [complete[1], *partial[1:], complete[2]])
        make()
        self.assertEqual(self.kinds(), [False, False])

    def test_a_restore_takes_the_newest_complete_one(self):
        full = self.backups.make()
        self.server.time += 60
        self.damage()
        partial = self.backups.make()
        fresh = self.moved()
        with redirect_stdout(io.StringIO()) as said:
            with patch.object(cli, "settings", return_value=fresh):
                cli.main(["backup", "restore"])
        self.assertIn(full.name, said.getvalue())
        self.assertIn(f"incomplete backup was not used: {partial.name}", said.getvalue())
        other = self.moved(storage__folder=str(self.server.home / "other"))
        with redirect_stdout(io.StringIO()) as said:
            with patch.object(cli, "settings", return_value=other):
                cli.main(["backup", "restore", partial.name])
        self.assertIn("lacks Field (", said.getvalue())
        self.assertNotIn("was not used", said.getvalue())

    def test_only_incomplete_backups_can_still_be_restored(self):
        self.damage()
        made = self.backups.make()
        self.assertEqual(backups.Backups(self.moved()).restore(None)[0], made.name)

    def test_the_name_cannot_be_changed(self):
        self.damage()
        made = self.backups.make()
        (self.away / made.name).rename(self.away / made.name.replace(".incomplete", ""))
        self.assertEqual(self.backups.list(), [])
        honest = backups.file_name(self.backups.key, made.made)
        (self.away / made.name.replace(".incomplete", "")).rename(self.away / honest)
        with self.assertRaisesRegex(Error, "does not match its name"):
            self.backups.check()

    def test_it_is_tried_again_an_hour_later(self):
        kept = self.file("Field").read_bytes()
        self.damage()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(backups.make_if_due(self.settings, self.server.clock), 3600)
        self.file("Field").write_bytes(kept)
        self.file("Field").chmod(0o600)
        self.server.time += 3600
        backups.make_if_due(self.settings, self.server.clock)
        self.assertEqual(self.kinds(), [True, False])

    def test_the_person_is_told(self):
        self.damage()
        with redirect_stdout(io.StringIO()) as said:
            backups.make_if_due(self.settings, self.server.clock)
        self.assertIn("incomplete, without Field", said.getvalue())
        entry = self.access.log(self.olive, 1)[0][-1]
        self.assertEqual((entry.outcome, entry.detail), ("refused", "incomplete, without Field"))
        self.server.time += 60
        with (
            redirect_stdout(io.StringIO()) as said,
            patch.object(cli, "settings", return_value=self.settings),
        ):
            with self.assertRaisesRegex(Error, "incomplete. Could not copy Field"):
                cli.main(["backup", "make"])
            cli.main(["backup", "list"])
            with self.assertRaisesRegex(Error, "is incomplete"):
                cli.main(["backup", "status"])
        self.assertIn(".incomplete.backup  incomplete", said.getvalue())


class Keeping(Home):
    def test_the_oldest_go_and_other_files_stay(self):
        (self.away / "photo.jpg").write_text("mine")
        chosen = self.moved(storage__folder=str(self.settings.folder), backups__keep="2")
        keeper = backups.Backups(chosen, clock=self.server.clock)
        names = []
        for _ in range(4):
            self.server.time += 60
            names.append(keeper.make().name)
        self.assertEqual([each.name for each in keeper.list()], names[2:])
        self.assertTrue((self.away / "photo.jpg").exists())

    def test_the_newest_copy_always_stays(self):
        chosen = self.moved(storage__folder=str(self.settings.folder), backups__keep="1")
        keeper = backups.Backups(chosen, clock=self.server.clock)
        with patch.object(backups.secrets, "token_hex", side_effect=["ffffffff", "00000000", "11111111"]):
            keeper.make()
            again = keeper.make()  # In the same second, with a name that would sort first.
            self.assertEqual(keeper.list(), [again])
            self.server.time -= 86400  # Somebody corrected the clock.
            earlier = keeper.make()
        self.assertEqual(keeper.list(), [earlier])
        self.assertEqual(keeper.check()[0], earlier.name)

    def test_a_backup_that_restore_would_refuse_does_not_count(self):
        good = self.backups.make()
        with self.access.store.transaction():
            self.access.store.db.execute("UPDATE activity SET detail='edited' WHERE number=2")
        self.server.time += 60
        with self.assertRaisesRegex(Error, "activity log was changed"):
            self.backups.make()
        self.assertEqual(self.backups.list(), [good])
        unchecked = self.moved(storage__folder=str(self.settings.folder), backups__check="false")
        keeper = backups.Backups(unchecked, clock=self.server.clock)
        keeper.make()
        with self.assertRaisesRegex(Error, "activity log was changed"):
            keeper.check()

    def test_planted_files_are_ignored(self):
        """Somebody who can only add files must not decide which backups are kept or restored."""
        chosen = self.moved(storage__folder=str(self.settings.folder), backups__keep="2")
        keeper = backups.Backups(chosen, clock=self.server.clock)
        real = [keeper.make().name]
        for salt in ("00000000", "deadbeef", "ffffffff"):
            (self.away / f"dailies-20991231T000000Z-{salt}-{'0' * 32}.backup").write_bytes(b"x")
        self.server.time += 60
        real.append(keeper.make().name)
        self.assertEqual([each.name for each in keeper.list()], real)
        self.assertEqual(keeper.check()[0], real[-1])
        self.assertEqual(len(list(self.away.iterdir())), 5)
        # An old backup under a newer real name is refused too.
        shutil.copy(self.away / real[0], self.away / real[1])
        with self.assertRaisesRegex(Error, "from another time"):
            keeper.check()

    def test_a_copy_that_cannot_be_read_back_does_not_count(self):
        with patch.object(backups, "unseal", side_effect=Error("This backup is damaged.")):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(backups.make_if_due(self.settings, self.server.clock), 3600)
        self.assertEqual(self.backups.list(), [])
        self.server.time += 3600
        backups.make_if_due(self.settings, self.server.clock)
        self.assertEqual(len(self.backups.list()), 1)

    def test_storage_trouble_after_sending(self):
        """A bad copy that cannot be deleted, or one that could not be fetched, never counts as proven."""

        class Awkward(backups.Folder):
            def drop(self, name):
                raise backups.StorageError("The backup storage refused this: AccessDenied.")

        class Silent(backups.Folder):
            def get(self, name, target):
                raise backups.StorageError("The backup storage cannot be used: ConnectTimeoutError.")

        for place, message, damage in (
            (Awkward(self.away), "is damaged", True),
            (Silent(self.away), "ConnectTimeout", False),
        ):
            with self.subTest(message):
                unproven, before = set(), len(self.backups.list())
                self.server.time += 40 * 86400
                bad = Error("This backup is damaged.") if damage else backups.unseal
                with patch.object(backups, "unseal", side_effect=bad):
                    with redirect_stdout(io.StringIO()) as said:
                        backups.make_if_due(self.settings, self.server.clock, place, unproven)
                self.assertIn(message, said.getvalue())
                self.assertEqual((len(unproven), len(self.backups.list())), (1, before + 1))
                self.server.time += 3600
                backups.make_if_due(self.settings, self.server.clock, None, unproven)
                self.assertEqual((len(unproven), len(self.backups.list())), (1, before + 2))

    def test_a_restore_replaces_nothing_that_appears_meanwhile(self):
        self.backups.make()
        fresh = self.moved()

        def late(*_):
            (fresh.folder / "access.db").write_text("mine")

        with patch.object(sqlite_backups, "ready", side_effect=late):
            with self.assertRaisesRegex(Error, "not empty"):
                backups.Backups(fresh).restore(None)
        self.assertEqual((fresh.folder / "access.db").read_text(), "mine")
        self.assertEqual([path.name for path in fresh.folder.iterdir()], ["access.db"])

    def test_zero_keeps_everything(self):
        chosen = self.moved(
            storage__folder=str(self.settings.folder), backups__keep="0", backups__check="false"
        )
        for _ in range(3):
            backups.Backups(chosen).make()
        self.assertEqual(len(self.backups.list()), 3)

    def test_a_missing_folder_is_not_made(self):
        self.away.rmdir()
        with self.assertRaisesRegex(Error, "Is its drive connected"):
            self.backups.make()
        self.assertFalse(self.away.exists())

    def test_names(self):
        with self.assertRaisesRegex(Error, "no backups yet"):
            self.backups.check()
        with self.assertRaisesRegex(Error, "backup list shows"):
            self.backups.check("../access.db")
        with self.assertRaisesRegex(Error, "no backup named"):
            self.backups.check(backups.file_name(self.backups.key, 1))


class OnTime(Home):
    def due(self):
        with redirect_stdout(io.StringIO()) as said:
            return backups.make_if_due(self.settings, self.server.clock), said.getvalue()

    def last(self):
        return self.access.log(self.olive, 1)[0][-1]

    def test_backups_are_made_on_time_and_recorded(self):
        self.assertEqual(self.due(), (3600, ""))
        self.assertEqual((self.last().action, self.last().outcome), ("server.backup", "done"))
        self.assertEqual(self.last().detail, self.backups.list()[0].name)
        self.server.time += 23.5 * 3600
        self.assertEqual(self.due(), (1800, ""))
        self.assertEqual(len(self.backups.list()), 1)
        self.server.time += 1800
        self.due()
        self.assertEqual(len(self.backups.list()), 2)

    def test_a_failure_is_recorded_and_tried_again(self):
        self.away.rename(self.away.parent / "gone")
        wait, said = self.due()
        self.assertEqual((wait, self.last().outcome, self.last().detail), (3600, "refused", "failed"))
        self.assertIn("Is its drive connected", said)
        with patch.object(backups, "Backups", side_effect=ValueError(SECRET)):
            self.assertNotIn(SECRET, self.due()[1])
        (self.settings.folder / "access.db").chmod(0o644)
        self.assertIn("could not record", self.due()[1])
        (self.settings.folder / "access.db").chmod(0o600)

    def test_unfinished_copies_are_dropped(self):
        old, new = (self.settings.folder / f".backup-{name}" for name in ("old", "new"))
        for path in (old, new):
            path.mkdir()
        os.utime(old, (self.server.time - 2 * 86400,) * 2)
        self.due()
        self.assertEqual((old.exists(), new.exists()), (False, True))

    def test_the_thread_stops(self):
        class Stop:
            waits = []

            def wait(self, seconds):
                self.waits.append(seconds)
                return len(self.waits) > 2

        with patch.object(backups, "make_if_due", side_effect=[10, 3600]):
            backups.make_forever(self.settings, Stop())
        self.assertEqual(Stop.waits, [5.0, 60, 3600])

    def test_the_server_makes_them_in_a_process_of_their_own(self):
        """Checking and packing a large history must not hold up the people using the server."""
        stop = threading.Event()
        here = AssertionError("the server's own process checked the history")
        with patch.object(sqlite_chain, "check_all", side_effect=here):
            thread = threading.Thread(target=serve.backups_apart, args=(self.settings, stop))
            thread.start()
            self.addCleanup(thread.join, 30)
            self.addCleanup(stop.set)
            until = time.monotonic() + 30
            while not self.backups.list() and time.monotonic() < until:
                time.sleep(0.2)
        self.assertEqual([each.incomplete for each in self.backups.list()], [False])
        stop.set()
        thread.join(30)
        self.assertFalse(thread.is_alive())

    def test_a_backup_process_that_died_is_started_again(self):
        started = []

        class Child:
            def __init__(self, **given):
                started.append(given["target"])

            def start(self):
                pass

            def is_alive(self):
                return False

        class Context:
            Event, Process = threading.Event, Child

        class Stop:
            waits = 0

            def wait(self, seconds):
                self.waits += 1
                return self.waits > 1

        serve.backups_apart(self.settings, Stop(), Context)
        self.assertEqual(started, [backups.make_apart] * 2)

    def test_the_backup_process_ends_when_the_server_is_gone(self):
        class Gone:
            def is_alive(self):
                return False

        def loop(settings, stop):
            self.assertTrue(stop.wait(0))

        with patch.object(backups.multiprocessing, "parent_process", return_value=Gone()):
            with patch.object(backups, "make_forever", side_effect=loop) as made:
                backups.make_apart(self.settings, threading.Event())
        made.assert_called_once()

    def test_the_server_starts_them(self):
        with (
            patch.object(serve.tls, "available", return_value=True),
            patch.object(serve, "configure"),
            patch.object(serve.uvicorn, "Server"),
            patch.object(serve, "backups_apart") as made,
            redirect_stdout(io.StringIO()),
        ):
            serve.run(self.settings)
            made.assert_called_once()
            self.settings.backup_key.unlink()
            with self.assertRaisesRegex(Error, "backups.key_file"):
                serve.run(self.settings)


class Choices(Home):
    def test_a_backup_is_never_kept_with_what_it_protects(self):
        data, home = str(self.settings.folder), self.server.home
        for changes, message in (
            ({"backups.to": ""}, "Set both backups.to"),
            ({"backups.key_file": f"{data}/key"}, "outside storage.folder"),
            ({"backups.to": f"{data}/copies"}, "apart"),
            ({"backups.to": str(home)}, "apart"),
            ({"backups.to": str(home / "secrets")}, "outside backups.to"),
            ({"backups.to": "s3://Bad_Bucket"}, "s3://BUCKET"),
            ({"backups.s3_address": "http://s3.example.com"}, "https://"),
            ({"backups.s3_key_id": "id"}, "Set both backups.s3_key_id"),
        ):
            with self.subTest(changes), self.assertRaisesRegex(Error, message):
                self.moved(
                    **{"storage__folder": data} | {k.replace(".", "__"): v for k, v in changes.items()}
                )

    def test_backups_are_off_until_chosen(self):
        with self.assertRaisesRegex(Error, "Set backups.to"):
            backups.Backups(Server(self).settings)


class Storage(http.server.BaseHTTPRequestHandler):
    """Just enough of S3 to answer the real client."""

    protocol_version = "HTTP/1.1"
    kept: dict = {}
    seen: list = []
    refuse = False

    def log_message(self, *_):
        pass

    def reply(self, code: int, body: bytes = b"", **headers) -> None:
        self.send_response(code)
        for name, value in {"Content-Length": str(len(body)), **headers}.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def answer(self) -> None:
        parts = urlsplit(self.path)
        name, query = unquote(parts.path).removeprefix("/vault/"), parse_qs(parts.query)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.seen.append((self.command, name, self.headers.get("Authorization", "")))
        if self.refuse:
            return self.reply(403, b"<Error><Code>AccessDenied</Code><Message>s3cret</Message></Error>")
        if "list-type" in query:
            names = sorted(each for each in self.kept if each.startswith(query.get("prefix", [""])[0]))
            start = int(query.get("continuation-token", ["0"])[0])
            more = (
                f"<NextContinuationToken>{start + 2}</NextContinuationToken>"
                if start + 2 < len(names)
                else ""
            )
            rows = "".join(
                f"<Contents><Key>{escape(each)}</Key></Contents>" for each in names[start : start + 2]
            )
            truncated = f"<IsTruncated>{'true' if more else 'false'}</IsTruncated>"
            text = f"<ListBucketResult>{truncated}{more}{rows}</ListBucketResult>"
            return self.reply(200, text.encode(), Content_Type="application/xml")
        if self.command == "PUT":
            self.kept[name] = body
            return self.reply(200, ETag='"x"')
        if self.command == "DELETE":
            self.kept.pop(name, None)
            return self.reply(204)
        if name not in self.kept:
            return self.reply(404)
        self.reply(200, self.kept[name], ETag='"x"', Last_Modified="Mon, 05 Jan 2026 09:00:00 GMT")

    do_GET = do_PUT = do_HEAD = do_DELETE = answer


class Offsite(Home):
    def setUp(self):
        super().setUp()
        Storage.kept, Storage.seen, Storage.refuse = {"dailies/note.txt": b"mine", "other": b"x"}, [], False
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Storage)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        client = boto3.client(
            "s3",
            endpoint_url=f"http://127.0.0.1:{server.server_port}",
            region_name="us-east-1",
            aws_access_key_id="id",
            aws_secret_access_key="s3cret",
            config=Config(
                s3=dict(addressing_style="path"),
                retries=dict(total_max_attempts=1),
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )
        self.addCleanup(client.close)
        self.place = backups.Bucket("vault", "dailies/", client)

    def test_the_whole_way_and_back(self):
        chosen = self.moved(storage__folder=str(self.settings.folder), backups__keep="3")
        away = backups.Backups(chosen, clock=self.server.clock, place=self.place)
        names = []
        for _ in range(5):
            self.server.time += 60
            names.append(away.make().name)
        self.assertEqual([each.name for each in away.list()], names[2:])
        self.assertEqual(
            sorted(Storage.kept),
            sorted([*(f"dailies/{n}" for n in names[2:]), "dailies/note.txt", "other"]),
        )
        self.assertNotIn(SECRET.encode(), b"".join(Storage.kept.values()))
        fresh = self.moved()
        name, contents = backups.Backups(fresh, clock=self.server.clock, place=self.place).restore(None)
        self.assertEqual((name, len(contents.names)), (names[-1], 3))

    def test_refusals_are_plain(self):
        away = backups.Backups(self.settings, place=self.place)
        with self.assertRaisesRegex(Error, "404"):
            away.check(backups.file_name(self.backups.key, 1))
        Storage.refuse = True
        for run in (away.list, away.make, lambda: self.place.put(self.settings.backup_key, "x")):
            with self.assertRaises(Error) as caught:
                run()
            self.assertIn("backup storage", str(caught.exception))
            self.assertNotIn("s3cret", str(caught.exception))

    def test_the_settings_reach_the_client(self):
        (self.server.home / "secrets" / "s3").write_text("s3cret")
        (self.server.home / "secrets" / "s3").chmod(0o600)
        chosen = self.moved(
            backups__to="s3://vault/a/b/",
            backups__s3_address="https://s3.example.com",
            backups__s3_region="eu-west-1",
            backups__s3_key_id="id",
            backups__s3_secret_file="secrets/s3",
        )
        place = backups.Backups(chosen).place
        self.addCleanup(place.client.close)
        self.assertEqual((place.bucket, place.folder), ("vault", "a/b/"))
        self.assertEqual(place.client.meta.endpoint_url, "https://s3.example.com")
        self.assertEqual(place.client.meta.region_name, "eu-west-1")
        plain = backups.bucket(self.moved(backups__to="s3://vault", backups__s3_region="us-east-1"))
        self.addCleanup(plain.client.close)
        self.assertEqual((plain.folder, plain.client.meta.endpoint_url[:8]), ("", "https://"))

    def test_the_missing_part_is_named(self):
        with (
            patch.dict("sys.modules", {"boto3": None}),
            self.assertRaisesRegex(Error, r"dailies-tracker\[s3\]"),
        ):
            backups.bucket(self.settings)


class Commands(Home):
    def setUp(self):
        super().setUp()
        names = {"backups.to": str(self.away), "backups.key_file": "secrets/backup"}
        self.enterContext(
            patch.dict(
                os.environ, {settings.BY_NAME[name].variable: value for name, value in names.items()}
            )
        )

    def run_cli(self, *args) -> str:
        with redirect_stdout(io.StringIO()) as out:
            cli.main(["--settings", str(self.server.home / "settings.toml"), "backup", *args])
        return out.getvalue()

    def test_the_commands(self):
        path = self.server.home / "secrets" / "another"
        self.assertIn("Copy it somewhere else now", self.run_cli("key", str(path)))
        self.assertTrue(backups.read_key(path))
        self.assertIn("No backups yet", self.run_cli("list"))
        with self.assertRaisesRegex(Error, "no backups yet"):
            self.run_cli("status")
        self.assertIn("fetched again", self.run_cli("make"))
        with patch.dict(os.environ, {settings.BY_NAME["backups.check"].variable: "false"}):
            self.assertNotIn("fetched again", self.run_cli("make"))
        found = json.loads(self.run_cli("list", "--json"))
        self.assertEqual(len(found), 2)
        self.assertIn(found[0]["name"], self.run_cli("list"))
        self.assertIn("with 2 projects", self.run_cli("check", found[0]["name"]))
        self.assertIn("newest backup is from", self.run_cli("status"))
        with patch.object(backups.time, "time", return_value=self.server.time + 3 * 86400):
            with self.assertRaisesRegex(Error, "newest backup is from"):
                self.run_cli("status")
        new = {settings.BY_NAME["storage.folder"].variable: str(self.server.home / "new")}
        with patch.dict(os.environ, new):
            self.assertIn("were canceled", self.run_cli("restore"))
        with patch.dict(os.environ, {name: value + "er" for name, value in new.items()}):
            self.assertIn("still work", self.run_cli("restore", "--keep-keys"))


if __name__ == "__main__":
    unittest.main()
