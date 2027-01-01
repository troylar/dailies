"""What health reports: what fails, what only warns, and that a late backup never restarts a container."""

import json
import shutil
import sqlite3
import unittest
from collections import namedtuple
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from dailies.tracker import Error

try:
    from dailies.server import backups, cli, health, serve, tls
    from dailies.server.sqlite_projects import Projects
    from tests.server_kit import OWNER, Server
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

Usage = namedtuple("Usage", "total used free")


class Health(unittest.TestCase):
    changes: dict = {}

    def setUp(self):
        self.server = Server(self, **self.changes)
        self.settings = self.server.settings
        self.folder = self.settings.folder
        access = self.server.access(self)
        olive = access.act_as(OWNER)
        work = Projects(access, self.folder)
        work.add(olive, "Portal")
        self.project = self.folder / "projects" / f"{access.projects(olive)[0].id}.db"
        tls.self_signed(self.folder, self.settings.host)
        self.enterContext(patch.object(serve, "healthy", return_value=True))
        self.enterContext(patch.object(shutil, "disk_usage", return_value=Usage(2**40, 0, 2**40)))

    def report(self, **options):
        return health.report(self.settings, clock=self.server.clock, **options)

    def command(self, *args):
        real = health.report

        def moved(settings, **options):
            return real(settings, clock=self.server.clock, **options)

        with (
            redirect_stdout(StringIO()) as said,
            patch.object(cli, "settings", return_value=self.settings),
            patch.object(health, "report", moved),
        ):
            try:
                cli.main(["health", *args])
            except Error as error:
                return said.getvalue(), str(error)
        return said.getvalue(), ""


class Serving(Health):
    def test_a_good_server(self):
        found = self.report()
        self.assertEqual((found["failures"], found["warnings"]), ([], []))
        self.assertEqual(found["facts"]["certificate_days"], tls.SELF_SIGNED_DAYS - 1)
        said, error = self.command()
        self.assertIn("The server answers.", said)
        self.assertEqual(error, "")
        self.assertTrue(json.loads(self.command("--json")[0])["healthy"])

    def test_no_answer(self):
        for broken in (dict(return_value=False), dict(side_effect=Error("There is no certificate."))):
            with patch.object(serve, "healthy", **broken):
                said, error = self.command()
                self.assertIn("does not answer", error)
                self.assertNotIn("The server answers", said)

    def test_a_damaged_access_file(self):
        for extra in ("-wal", "-shm"):
            Path(f"{self.folder / 'access.db'}{extra}").unlink(missing_ok=True)
        (self.folder / "access.db").write_bytes(b"not a database" * 100)
        for args in ((), ("--serving",)):
            self.assertIn("access file cannot be read", self.command(*args)[1])

    def test_a_damaged_project_fails_but_does_not_restart_a_container(self):
        for damage in (lambda: self.project.write_bytes(b"x" * 5000), self.project.unlink):
            damage()
            self.assertIn("Portal cannot be read", self.command()[1])
            self.assertEqual(self.command("--serving")[1], "")

    def test_looking_never_creates_a_missing_access_file(self):
        """A new empty file would stop the server from being set up."""
        for extra in ("", "-wal", "-shm"):
            Path(f"{self.folder / 'access.db'}{extra}").unlink(missing_ok=True)
        self.assertIn("access file cannot be read", self.command()[1])
        self.assertFalse((self.folder / "access.db").exists())

    def test_missing_data_fails(self):
        shutil.rmtree(self.folder)
        found = self.report()
        self.assertIn("access file cannot be read", " ".join(found["failures"]))

    def test_a_project_in_another_format_fails(self):
        with closing(sqlite3.connect(self.project)) as db:
            db.execute("PRAGMA user_version=99")
        self.assertIn("Portal cannot be read", self.command()[1])


class Warnings(Health):
    def test_little_disk_space(self):
        with patch.object(shutil, "disk_usage", return_value=Usage(2**40, 0, 1000)):
            said, error = self.command()
            self.assertEqual(error, "")
            self.assertIn("Warning: Little disk space is left.", said)
            self.assertIn("Little disk space", self.command("--strict")[1])

    def test_a_certificate_near_its_end(self):
        with patch.object(tls, "days_left", return_value=3):
            said, error = self.command()
        self.assertEqual(error, "")
        self.assertIn("ends in 3 days. Renew it, then restart.", said)
        (self.folder / "self-signed.crt").write_text("damaged")
        self.assertIn("cannot be read", self.command()[0])


class TwoCertificates(Health):
    changes = dict(security__quantum_certificate="true")

    def test_both_are_counted(self):
        tls.self_signed(self.folder, self.settings.host, tls.QUANTUM, 100)
        self.assertEqual(self.report()["facts"]["quantum_certificate_days"], 99)


class Backups(Health):
    def setUp(self):
        self.away = None
        self.changes = dict(backups__to="drive", backups__key_file="secrets/backup")
        super().setUp()
        self.away = Path(self.server.home) / "drive"
        self.away.mkdir()
        backups.new_key(self.settings.backup_key)
        self.keeper = backups.Backups(self.settings, clock=self.server.clock)

    def warnings(self):
        return " ".join(self.report()["warnings"])

    def test_a_late_backup_only_warns(self):
        self.assertIn("no complete backup", self.warnings())
        self.keeper.make()
        self.server.time += 3600
        found = self.report()
        self.assertEqual((found["warnings"], found["facts"]["backup_age_hours"]), ([], 1))
        self.server.time += 47 * 3600
        self.assertIn("48 hours old", self.warnings())
        self.assertEqual(self.command()[1], "")
        self.assertEqual(self.command("--serving")[1], "")
        self.assertIn("48 hours old", self.command("--strict")[1])

    def test_an_incomplete_backup_warns(self):
        self.keeper.make()
        self.server.time += 60
        self.project.unlink()
        self.keeper.make()
        self.assertIn("newest backup is incomplete", self.warnings())

    def test_backups_that_cannot_be_looked_at(self):
        self.away.rmdir()
        self.assertIn("Is its drive connected", self.warnings())
        with patch.object(backups.Backups, "list", side_effect=ValueError("private")):
            warned = self.warnings()
        self.assertIn("ValueError", warned)
        self.assertNotIn("private", warned)
