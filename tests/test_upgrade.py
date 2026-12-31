"""Data an earlier release saved stays as it is, and every surface gives the same upgrade steps."""

import hashlib
import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing, redirect_stdout
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from dailies import cli, upgrade, web
from dailies.storage import Store
from dailies.tracker import Error


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "work.db"
        environment = patch.dict(os.environ, DAILIES_DB=str(self.path))
        environment.start()
        self.addCleanup(environment.stop)
        with closing(Store(self.path).db):
            pass

    def saved_as(self, schema):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(f"PRAGMA user_version={schema}")

    def digest(self):
        return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            cli.main(list(args))
        return output.getvalue()

    def test_names_a_release_only_when_the_format_says_so(self):
        for schema, release in ((4, "0.2"), (5, "0.3")):
            self.assertIn(f"format Dailies {release} used", upgrade.words(schema))
        self.assertIn("in an older format", upgrade.words(3))
        self.assertNotIn("Dailies 0.1", upgrade.words(3))

    def test_back_up_comes_before_the_upgrade(self):
        self.assertEqual(
            [step["command"] for step in upgrade.guide(4)["steps"]],
            ["dailies backup ~/dailies-before-upgrade.db", "dailies watch --once"],
        )

    def test_reads_refuse_older_data_with_the_steps_and_leave_it_alone(self):
        for schema in (4, 5):
            self.saved_as(schema)
            before = self.digest()
            for options in (dict(read_only=True), dict(existing=True)):
                with self.assertRaises(upgrade.Outdated) as refusal:
                    Store(self.path, **options)
                self.assertEqual(str(refusal.exception), upgrade.words(schema))
            with self.assertRaises(upgrade.Outdated):
                self.command("list")
            self.assertIn(upgrade.words(schema), self.command("info"))
            self.assertEqual(self.digest(), before)

    def test_newer_and_blank_data_get_no_upgrade_steps(self):
        for schema in (0, 999):
            self.saved_as(schema)
            with self.assertRaisesRegex(Error, "Database version differs") as refusal:
                Store(self.path, read_only=True)
            self.assertNotIsInstance(refusal.exception, upgrade.Outdated)
            self.assertNotIn("Upgrade your data.", self.command("info"))

    def test_web_sends_the_steps_and_recovers_after_the_upgrade(self):
        self.saved_as(5)
        before = self.digest()
        with web.server(self.path, 0, False) as http:
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:

                def get(query):
                    with closing(HTTPConnection(*http.server_address, timeout=5)) as client:
                        client.request("GET", "/api/work?" + query, headers={"X-Dailies": "1"})
                        response = client.getresponse()
                        return response.status, json.loads(response.read())

                for query in ("view=now", "view=portfolio", "view=people", "view=work"):
                    status, body = get(query)
                    self.assertEqual((status, body["upgrade"]), (503, upgrade.guide(5)), query)
                    self.assertEqual(body["error"], upgrade.words(5))
                self.assertEqual(self.digest(), before)
                self.command("watch", "--once")
                status, body = get("view=now")
                self.assertEqual(status, 200)
                self.assertNotIn("upgrade", body)
            finally:
                http.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
