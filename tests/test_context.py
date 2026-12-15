"""Issue purpose and local edits."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, web
from dailies.storage import Store, description
from dailies.tracker import Error


class Context(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        self.enterContext(
            patch.dict(
                os.environ, HOME=str(self.path.parent), DAILIES_DB=str(self.path), DAILIES_SESSION=""
            )
        )

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(list(args))
        return out.getvalue()

    def test_revisions(self):
        self.command("plan", "A", "Handoff", "--description", "First shift")
        self.assertIn("First shift", self.command("show", "A"))
        self.command("describe", "A", "Second shift")
        self.assertEqual(json.loads(self.command("show", "A", "--json"))["description"], "Second shift")
        revision = dict(key="A", revision=3, action="describe", description="Why\n<example>")
        web.edit_task(self.path, revision)
        with self.assertRaises(Error):
            web.edit_task(self.path, revision)
        issue = web.view(self.path, "view=work&key=A", None, True)[2]["issue"]
        self.assertEqual(issue["description"], revision["description"])
        self.command("describe", "A", "--clear")
        self.assertEqual(json.loads(self.command("show", "A", "--json"))["description"], "")

    def test_legacy_and_validation(self):
        store = Store(self.path)
        self.addCleanup(store.db.close)
        for bad in (" ", "a" * 2001, "a\n" * 32, "a\tb"):
            with self.assertRaises(Error):
                store.write("A", "plan", "me", title="Test", description=bad)
        store.write("A", "plan", "me", title="Test")
        store.write("A", "note", "me", detail="Issue context · legacy")
        store.write("A", "note", "me", detail="more news")
        self.assertEqual(description(store.read("A")), "legacy")
        with self.assertRaises(Error):
            web.edit_task(self.path, dict(key="A", action="describe", revision=3, description=None))
