"""The server's storage contract. Another database passes by subclassing StoreContract."""

import ast
import sqlite3
import tempfile
import threading
import unittest
import unittest.mock
from pathlib import Path

from dailies import server
from dailies.server.roles import Role
from dailies.server.sqlite_store import APPLICATION_ID, SqliteStore
from dailies.server.store import AccessStore, Entry, Key, Person, Project, StoreError

DANA = Person("p1", "dana@example.com", "Dana", False, 10)
OLIVE = Person("p2", "olive@example.com", "Olive", True, 10)
PORTAL, FIELD = Project("j1", "Portal", 10), Project("j2", "Field app", 10)


def entry(number: int, at: int = 10, outcome: str = "done") -> Entry:
    return Entry(number, at, "p1", "", "test", "role.set", outcome, "j1", "p2", "é", f"h{number}")


class StoreContract:
    store: AccessStore

    def open(self) -> AccessStore:
        """Open one more connection to the same data. The test closes it."""
        raise NotImplementedError

    def fill(self) -> None:
        with self.store.transaction():
            for person in (DANA, OLIVE):
                self.store.add_person(person)
            for project in (PORTAL, FIELD):
                self.store.add_project(project)

    def key(self, id: str = "k1", projects=("j1", "j2"), person: str = "p1") -> Key:
        key = Key(id, "laptop", person, frozenset(projects), False, 10, 99)
        with self.store.transaction():
            self.store.add_key(key, f"digest-{id}")
        return key

    def test_people(self):
        self.fill()
        self.assertEqual(self.store.person("p1"), DANA)
        self.assertEqual(self.store.person_by_email("dana@example.com"), DANA)
        self.assertIsNone(self.store.person("p9"))
        self.assertIsNone(self.store.person_by_email("nobody@example.com"))
        self.assertEqual(self.store.owners(), [OLIVE])
        with self.store.transaction():
            self.store.make_owner("p1")
        self.assertEqual([p.id for p in self.store.owners()], ["p1", "p2"])
        with self.store.transaction():
            self.store.remove_person("p1", 20)
        self.assertEqual(self.store.person("p1").removed, 20)
        self.assertIsNone(self.store.person_by_email("dana@example.com"))
        with self.store.transaction():
            self.store.add_person(Person("p3", "dana@example.com", "Dana", False, 30))
        self.assertEqual(self.store.person_by_email("dana@example.com").id, "p3")

    def test_projects_ignore_case_and_free_their_name(self):
        self.fill()
        self.assertEqual(self.store.project_named("PORTAL"), PORTAL)
        self.assertEqual(self.store.projects(), [FIELD, PORTAL])
        self.key()
        with self.store.transaction():
            self.store.set_role("p1", "j1", Role.MEMBER)
            self.store.remove_project("j1", 20)
        self.assertIsNone(self.store.project_named("Portal"))
        self.assertIsNone(self.store.role("p1", "j1"))
        self.assertEqual(self.store.key("k1").projects, {"j2"})
        with self.store.transaction():
            self.store.add_project(Project("j3", "portal", 30))
        self.assertEqual(self.store.project_named("Portal").id, "j3")

    def test_roles_and_memberships(self):
        self.fill()
        with self.store.transaction():
            self.store.set_role("p1", "j1", Role.CLIENT)
            self.store.set_role("p1", "j1", Role.MANAGER)
            self.store.set_role("p1", "j2", Role.MEMBER)
        self.assertEqual(self.store.role("p1", "j1"), Role.MANAGER)
        self.assertEqual(self.store.projects("p1"), [FIELD, PORTAL])
        everyone = [
            (m.person.id, m.project and m.project.id, m.role and str(m.role))
            for m in self.store.memberships()
        ]
        self.assertEqual(everyone, [("p1", "j2", "member"), ("p1", "j1", "manager"), ("p2", None, None)])
        self.assertEqual([m.project for m in self.store.memberships("p1")], [PORTAL])
        self.assertEqual(self.store.memberships("p2"), [])

    def test_dropping_roles_takes_keys_along(self):
        self.fill()
        self.key()
        self.key("k2", person="p2")
        with self.store.transaction():
            self.store.set_role("p1", "j1", Role.MEMBER)
            self.store.set_role("p1", "j2", Role.MEMBER)
            self.store.drop_roles("p1", "j1")
        self.assertEqual(self.store.projects("p1"), [FIELD])
        self.assertEqual(self.store.key("k1").projects, {"j2"})
        self.assertEqual(self.store.key("k2").projects, {"j1", "j2"})
        with self.store.transaction():
            self.store.drop_roles("p1")
        self.assertEqual((self.store.projects("p1"), self.store.key("k1").projects), ([], frozenset()))

    def test_keys(self):
        self.fill()
        first, second = self.key(), self.key("k2", ("j1",), "p2")
        self.assertEqual(self.store.key_by_digest("digest-k1"), first)
        self.assertIsNone(self.store.key_by_digest("digest-k9"))
        self.assertEqual(self.store.keys(), [first, second])
        self.assertEqual(self.store.keys("p2"), [second])
        with self.store.transaction():
            self.store.use_key("k1", 50)
            self.store.remove_key("k2", 60)
        self.assertEqual((self.store.key("k1").last_used, self.store.key("k2").removed), (50, 60))
        self.assertEqual([k.id for k in self.store.keys()], ["k1"])
        with self.store.transaction():
            self.store.remove_keys("p1", 70)
            self.store.remove_keys("p2", 70)
        self.assertEqual((self.store.key("k1").removed, self.store.key("k2").removed), (70, 60))

    def test_log(self):
        self.assertIsNone(self.store.last_entry())
        with self.store.transaction():
            for number in range(1, 6):
                self.store.add_entry(entry(number, number * 10, "refused" if number == 2 else "done"))
        self.assertEqual(self.store.last_entry(), entry(5, 50))
        self.assertEqual([e.number for e in self.store.entries(2, 2)], [3, 4])
        self.assertEqual([e.number for e in self.store.recent(2)], [5, 4])
        self.assertEqual([e.number for e in self.store.recent(9, "refused")], [2])
        self.assertEqual(self.store.first_entry_since(25), 3)
        self.assertIsNone(self.store.first_entry_since(51))
        with self.store.transaction():
            self.assertEqual(self.store.drop_entries_before(3), 2)
        self.assertEqual([e.number for e in self.store.entries(0, 9)], [3, 4, 5])

    def test_names_include_the_removed(self):
        self.fill()
        self.key()
        with self.store.transaction():
            self.store.remove_person("p1", 20)
        found = self.store.names(["p1", "j2", "k1", "", "gone"])
        self.assertEqual(found, {"p1": "dana@example.com", "j2": "Field app", "k1": "laptop"})
        self.assertEqual(self.store.names([]), {})

    def test_settings(self):
        self.assertIsNone(self.store.setting("a"))
        with self.store.transaction():
            self.store.set_setting("a", "1")
            self.store.set_setting("a", "2")
        self.assertEqual(self.store.setting("a"), "2")

    def test_a_failed_transaction_saves_nothing(self):
        with self.assertRaises(KeyError), self.store.transaction():
            self.store.add_person(DANA)
            raise KeyError
        self.assertIsNone(self.store.person("p1"))
        self.fill()
        with self.assertRaises(StoreError), self.store.transaction():
            self.store.set_setting("a", "1")
            self.store.add_person(Person("p9", DANA.email, "Copy", False, 1))
        self.assertIsNone(self.store.setting("a"))

    def test_reading_does_not_move(self):
        self.fill()
        other = self.open()
        self.addCleanup(other.close)
        with self.store.reading():
            self.assertEqual(len(self.store.projects()), 2)
            with other.transaction():
                other.add_project(Project("j3", "Third", 10))
            self.assertEqual(len(self.store.projects()), 2)
        self.assertEqual(len(self.store.projects()), 3)

    def test_writers_take_turns(self):
        with self.store.transaction():
            self.store.set_setting("n", "0")

        def add():
            store = self.open()
            for _ in range(25):
                with store.transaction():
                    store.set_setting("n", str(int(store.setting("n")) + 1))
            store.close()

        threads = [threading.Thread(target=add) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(self.store.setting("n"), "100")


class Sqlite(StoreContract, unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "data" / "access.db"
        self.store = SqliteStore(self.path, create=True)
        self.addCleanup(self.store.close)

    def open(self):
        return SqliteStore(self.path)

    def test_only_this_account_can_open_the_data(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        self.path.chmod(0o640)
        with self.assertRaisesRegex(StoreError, "Only your account"):
            self.open()
        self.path.chmod(0o600)
        self.path.parent.chmod(0o770)
        with self.assertRaisesRegex(StoreError, "Others can replace"):
            self.open()

    def test_a_link_is_refused(self):
        link = self.path.with_name("link.db")
        link.symlink_to(self.path)
        with self.assertRaisesRegex(StoreError, "Only your account"):
            SqliteStore(link)

    def test_setup_happens_once(self):
        with self.assertRaisesRegex(StoreError, "already set up"):
            SqliteStore(self.path, create=True)
        self.assertTrue(self.path.is_file())
        with self.assertRaisesRegex(StoreError, "dailies-server init"):
            SqliteStore(self.path.with_name("none.db"))
        with self.assertRaisesRegex(StoreError, "Cannot use"):
            SqliteStore(self.path / "below" / "access.db", create=True)

    def test_other_files_are_refused(self):
        for name, prepare, message in (
            ("local.db", "PRAGMA user_version=1", "not Dailies server data"),
            (
                "new.db",
                f"PRAGMA application_id={APPLICATION_ID};PRAGMA user_version=99",
                "different version",
            ),
        ):
            path = self.path.with_name(name)
            path.touch(0o600)
            db = sqlite3.connect(path)
            db.executescript(prepare)
            db.close()
            with self.assertRaisesRegex(StoreError, message):
                SqliteStore(path)
        damaged = self.path.with_name("damaged.db")
        damaged.touch(0o600)
        damaged.write_bytes(b"not a database" * 100)
        with self.assertRaisesRegex(StoreError, "Restore a backup"):
            SqliteStore(damaged)

    def test_a_failed_setup_leaves_nothing_behind(self):
        path = self.path.with_name("fresh.db")
        with unittest.mock.patch("dailies.server.sqlite_store.SCHEMA", "nonsense;"):
            with self.assertRaises(StoreError):
                SqliteStore(path, create=True)
        self.assertFalse(path.exists())
        with unittest.mock.patch("sqlite3.connect", side_effect=sqlite3.OperationalError):
            with self.assertRaisesRegex(StoreError, "Cannot open"):
                SqliteStore(self.path)


class OneStorageLayer(unittest.TestCase):
    def test_sql_stays_in_the_sqlite_modules(self):
        for path in Path(server.__file__).parent.rglob("*.py"):
            if path.name in ("sqlite_store.py", "sqlite_projects.py"):
                continue
            for node in ast.walk(ast.parse(path.read_text())):
                names = (
                    [a.name for a in node.names]
                    if isinstance(node, ast.Import)
                    else [node.module or ""]
                    if isinstance(node, ast.ImportFrom)
                    else []
                )
                self.assertFalse({"sqlite3", "sqlcipher3"} & set(names), f"{path.name} imports a database")
                called = isinstance(node, ast.Attribute) and node.attr in ("execute", "executemany")
                self.assertFalse(called, f"{path.name} runs SQL")
                opened = isinstance(node, ast.Name) and node.id == "Store" and path.name != "cli.py"
                self.assertFalse(opened, f"{path.name} opens a project without the access check")
