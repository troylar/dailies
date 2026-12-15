"""Local issue file evidence."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, web
from dailies.storage import Store
from dailies.tracker import Error


class Attachments(unittest.TestCase):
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

    def test_files(self):
        self.command("plan", "A", "Example")
        self.command("plan", "B", "Other")
        sample = self.path.parent / "screen.png"
        sample.write_bytes(b"example image")
        self.command("attach", "A", "--add", str(sample))
        self.assertIn("screen.png", self.command("show", "A"))
        self.assertIn("screen.png", self.command("attach", "A"))
        (item,) = json.loads(self.command("attach", "A", "--json"))
        uid = item["id"]
        self.assertEqual(
            web.view(self.path, "view=work&key=A", None, True)[2]["issue"]["attachments"], [item]
        )
        self.assertNotIn(sample.name, self.command("timeline", "A", "--json"))
        copy = self.path.parent / "copy.png"
        args = ("--get", uid, "--output", str(copy))
        with self.assertRaises(Error):
            self.command("attach", "B", *args)
        self.command("attach", "A", *args)
        self.assertEqual(copy.read_bytes(), sample.read_bytes())
        with self.assertRaises(FileExistsError):
            self.command("attach", "A", *args)
        store = Store(self.path)
        self.addCleanup(store.db.close)
        with store.db:
            store.db.execute("UPDATE attachments SET digest='changed'")
        with self.assertRaises(Error):
            self.command("attach", "A", *args)
        with self.assertRaises(Error):
            self.command("attach", "B", "--remove", uid)
        self.command("attach", "A", "--remove", uid)
        self.assertEqual(json.loads(self.command("attach", "A", "--json")), [])

    def test_invalid(self):
        self.command("plan", "A", "Example")
        sample = self.path.parent / "zero"
        sample.touch()
        for options in [
            ("--add", str(sample)),
            ("--add", str(sample.parent)),
            ("--get", "id"),
            ("--remove", "bad", "--output", "file"),
        ]:
            with self.assertRaises(Error):
                self.command("attach", "A", *options)
