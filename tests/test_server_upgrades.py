"""Project files from an older format upgrade when the server starts. The newer format here is made up."""

import io
import shutil
import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import storage
from dailies.tracker import Error

try:
    from dailies.server import serve
    from dailies.server import sqlite_upgrades as upgrades
    from dailies.server.access import Refused
    from dailies.server.sqlite_projects import Projects
    from tests.server_kit import OWNER, Server
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

NEWER = storage.SCHEMA_VERSION + 1


class Upgrading(unittest.TestCase):
    def setUp(self):
        self.server = Server(self)
        self.folder = self.server.settings.folder
        self.access = self.server.access(self)
        self.olive = self.access.act_as(OWNER)
        self.work = Projects(self.access, self.folder)
        for name in ("Field", "Portal"):
            self.work.add(self.olive, name)
            self.work.call(self.olive, name, "create_issue", dict(key="A-1", title="x", tasks=["One"]))
        self.files = {
            row.name: self.folder / "projects" / f"{row.id}.db" for row in self.access.projects(self.olive)
        }
        self.copies = self.folder / "before-upgrade" / f"format-{storage.SCHEMA_VERSION}-to-{NEWER}"

    def newer(self):
        return patch.object(storage, "SCHEMA_VERSION", NEWER)

    def upgrade(self):
        with redirect_stdout(io.StringIO()) as said:
            return upgrades.upgrade(self.folder), said.getvalue()

    def formats(self):
        return {name: upgrades.version(path) for name, path in self.files.items()}

    def title(self):
        return self.work.call(self.olive, "Portal", "show_issue", dict(issue="A-1"))["title"]

    def test_nothing_to_do_changes_nothing(self):
        self.assertEqual(self.upgrade(), ([], ""))
        self.assertFalse((self.folder / "before-upgrade").exists())
        self.assertEqual(upgrades.upgrade(self.folder / "missing"), [])

    def test_each_project_is_copied_and_upgraded(self):
        with self.newer():
            with self.assertRaises(Error):
                self.title()
            done, said = self.upgrade()
            self.assertEqual(done, ["Field", "Portal"])
            self.assertIn("upgraded Portal", said)
            self.assertEqual(self.formats(), dict(Field=NEWER, Portal=NEWER))
            self.assertEqual(self.title(), "x")
            self.assertEqual(self.upgrade()[0], [])
        for path in [self.copies / "access.db", *(self.copies / "projects").iterdir()]:
            self.assertEqual(path.stat().st_mode & 0o077, 0, path)
        for path in self.files.values():
            self.assertEqual(upgrades.version(self.copies / "projects" / path.name), NEWER - 1)

    def test_putting_the_copies_back_signs_everyone_out(self):
        """Keys and sessions ended after the upgrade must not come back with the old access file."""
        secret = self.access.add_key(self.olive, "bot", ["Portal"])[1]
        live = self.folder / "access.db"
        with closing(sqlite3.connect(live)) as db, db:
            person = db.execute("SELECT id FROM people").fetchone()[0]
            db.execute("INSERT INTO invites VALUES ('i', ?, 9999999999)", (person,))
            db.execute("INSERT INTO sessions VALUES ('s', ?, 1, 1, 9999999999, NULL, 0)", (person,))
            db.execute("INSERT INTO flows VALUES ('f', 'k', '{}', 9999999999)")
        with self.newer():
            self.upgrade()
        self.assertEqual(self.signed_in(live), (1, 1, 1, 1), "upgrading ends nothing")
        copy = self.copies / "access.db"
        self.assertEqual(self.signed_in(copy), (0, 0, 0, 0))
        self.assertEqual(copy.stat().st_mode & 0o077, 0)
        self.access.store.close()  # The server is stopped.
        for extra in ("-wal", "-shm"):
            Path(f"{live}{extra}").unlink(missing_ok=True)
        shutil.copyfile(copy, live)
        with self.assertRaises(Refused):
            self.server.access(self).use_key(secret)

    def signed_in(self, path):
        """Count the sessions, invites, sign-in steps and working keys in an access file."""
        with closing(sqlite3.connect(path)) as db:
            return tuple(
                db.execute(f"SELECT count(*) FROM {what}").fetchone()[0]
                for what in ("sessions", "invites", "flows", "keys WHERE removed IS NULL")
            )

    def test_the_server_does_not_start_when_one_fails(self):
        real = storage.Store._upgrade

        def fail(store):
            if store.db.execute("PRAGMA database_list").fetchone()[2].endswith(self.files["Portal"].name):
                raise sqlite3.OperationalError("disk I/O error")
            real(store)

        with self.newer(), patch.object(storage.Store, "_upgrade", fail):
            with self.assertRaisesRegex(Error, "did not start. Portal could not be upgraded"):
                self.upgrade()
            self.assertEqual(self.formats(), dict(Field=NEWER, Portal=NEWER - 1))
        with self.newer():
            self.assertEqual(self.upgrade()[0], ["Portal"])
        for path in self.files.values():
            self.assertEqual(upgrades.version(self.copies / "projects" / path.name), NEWER - 1)

    def test_nothing_changes_when_a_copy_cannot_be_made(self):
        with self.newer():
            with patch.object(upgrades.sqlite_backups, "sound", return_value=False):
                with self.assertRaisesRegex(Error, "Field could not be copied.*Nothing was changed"):
                    self.upgrade()
            with patch.object(upgrades.sqlite_backups, "_copy", side_effect=sqlite3.OperationalError):
                with self.assertRaisesRegex(Error, "the access file could not be copied"):
                    self.upgrade()
        self.assertEqual(self.formats(), dict(Field=NEWER - 1, Portal=NEWER - 1))

    def test_a_preview_file_stops_the_server_and_stays_as_it_was(self):
        with closing(sqlite3.connect(self.files["Portal"])) as db, db:
            db.execute("CREATE TABLE chain(number INTEGER)")
        before = {name: path.read_bytes() for name, path in self.files.items()}
        self.assertEqual(upgrades.unreadable(self.folder), ["Portal"])
        refusal = "did not start. An unreleased preview .* Portal. Nothing was changed"
        for schema in (storage.SCHEMA_VERSION, NEWER):
            with (
                self.subTest(schema=schema),
                patch.object(storage, "SCHEMA_VERSION", schema),
                patch.object(serve.tls, "available", return_value=True),
                patch.object(serve.uvicorn, "Server") as listening,
            ):
                with self.assertRaisesRegex(Error, refusal):
                    serve.run(self.server.settings)
                listening.assert_not_called()
        self.assertEqual({name: path.read_bytes() for name, path in self.files.items()}, before)
        self.assertFalse((self.folder / "before-upgrade").exists())

    def test_a_file_that_is_not_a_database_is_not_taken_for_a_preview(self):
        self.files["Field"].write_bytes(b"not a database" * 100)
        self.assertFalse(upgrades._preview(self.files["Field"]))

    def test_a_file_from_a_newer_version_stops_the_server(self):
        with closing(sqlite3.connect(self.files["Portal"])) as db:
            db.execute(f"PRAGMA user_version={NEWER}")
        with self.assertRaisesRegex(Error, "newer version of Dailies made the data for Portal"):
            self.upgrade()

    def test_a_damaged_or_missing_file_does_not_stop_the_others(self):
        self.files["Field"].write_bytes(b"not a database" * 100)
        with self.newer():
            done, said = self.upgrade()
        self.assertEqual(done, ["Portal"])
        self.assertIn("cannot read Field", said)
        self.files["Field"].unlink()
        with self.newer():
            self.assertEqual(self.upgrade()[0], [])

    def test_a_damaged_access_file_is_left_to_the_server_to_report(self):
        (self.folder / "access.db").write_bytes(b"not a database" * 100)
        self.assertEqual(self.upgrade()[0], [])

    def test_serve_upgrades_first(self):
        order = []
        with (
            patch.object(serve.tls, "available", return_value=True),
            patch.object(serve.sqlite_upgrades, "upgrade", side_effect=lambda _: order.append("upgrade")),
            patch.object(serve, "prepare", side_effect=lambda _: order.append("prepare")),
            patch.object(serve, "configure"),
            patch.object(serve.uvicorn, "Server"),
            redirect_stdout(io.StringIO()),
        ):
            serve.run(self.server.settings)
        self.assertEqual(order, ["upgrade", "prepare"])
