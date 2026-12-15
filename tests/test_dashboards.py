"""Local dashboard contracts."""

import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import closing, redirect_stdout
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from dailies import cli, dashboards, web
from dailies.storage import Store
from dailies.tracker import Error


class Dashboards(unittest.TestCase):
    def setUp(self):
        self.doc = dict(
            version=1,
            title="Private board",
            widgets=["progress", "issues", "states", "requests"],
            order="priority",
            scope={"projects": ["Personal"]},
        )
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=str(self.path.parent),
                DAILIES_DB=str(self.path),
                DAILIES_SESSION="",
                DAILIES_USER="Sam",
            )
        )

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(list(args))
        return out.getvalue()

    def test_http(self):
        self.command("plan", "A", "Test")
        http = self.enterContext(web.server(self.path, 0, False))
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(http.shutdown)
        host = f"127.0.0.1:{http.server_port}"
        headers = {"Origin": "http://" + host, "X-Dailies": "1", "Content-Type": "application/json"}

        def post():
            with closing(HTTPConnection(host, timeout=4)) as connection:
                connection.request(
                    "POST",
                    "/api/views",
                    body=json.dumps(dict(op="save", id="day", base=0, definition=self.doc)),
                    headers=headers,
                )
                response = connection.getresponse()
                return response.status, response.read()

        self.assertEqual(post()[0], 404)
        http.edit = True
        status, body = post()
        self.assertEqual(status, 204)
        self.assertEqual(post()[0], 409)
        report = web.view(self.path, "view=views&id=day", None, False)[2]
        self.assertEqual(report["definition"], self.doc)
        directory = web.view(self.path, "view=views", None, False)[2]
        self.assertNotIn("template", directory)
        self.assertEqual(directory["views"][0]["id"], "day")
        self.assertEqual(dashboards.parse(report["template"]), dashboards.portable(self.doc))
        with self.assertRaises(Error):
            web.view(self.path, "view=views&id=day", None, True)

    def test_versions_and_scope(self):
        self.assertEqual(self.command("views"), "")
        self.assertFalse(self.path.exists())
        self.command("plan", "A", "Open")
        self.command("add", "A", "Review")
        self.command("wait", "A", "1", "Inspect", "--on", "Sam")
        file = self.path.parent / "personal.yaml"
        file.write_text(json.dumps(self.doc))
        self.assertIn("Valid", self.command("views", "--validate", str(file)))
        save = ["views", "day", "--save", str(file), "--base"]
        self.assertIn("Review", self.command(*save, "0"))
        self.assertIn("Private board", self.command("views"))

        def show():
            return json.loads(self.command("views", "day", "--json"))

        first = show()
        self.assertEqual(
            first["widgets"], web.view(self.path, "view=views&id=day", None, False)[2]["widgets"]
        )
        self.command("plan", "X", "Hidden", "--project", "Other")
        self.command("add", "X", "Out of scope")
        self.assertEqual(first["widgets"], show()["widgets"])
        self.assertNotIn("Hidden", str(show()))
        with self.assertRaises(Error):
            self.command("views", "day", "--user", "Other")
        self.command("views", "day", "--pin", "1", "--base", "1")
        file.write_text(
            json.dumps(self.doc | dict(title="Another", scope={"issues": ["X", "Missing"]}, order="recent"))
        )
        self.assertIn("Partial", self.command(*save, "1"))
        with self.assertRaises(Error):
            self.command(*save, "1")
        self.assertEqual(show()["revision"], 1)
        self.command("done", "A", "1")
        self.assertEqual(show()["widgets"][0]["value"]["done"], 1)
        self.assertEqual(show()["widgets"][3]["value"]["total"], 0)
        self.assertIn("Another", self.command("views", "day", "--unpin", "--base", "2"))
        self.assertIn("Another", self.command("views", "day", "--diff", "1", "2"))
        self.command("views", "day", "--restore", "1", "--base", "2")
        self.assertEqual((show()["head"], show()["restored"]), (3, 1))
        template = self.command("views", "day", "--share")
        self.assertNotIn("Personal", template)
        self.assertNotIn("Private", template)
        self.assertEqual(set(dashboards.parse(template)), dashboards.FIELDS)
        file.write_text(template)
        self.assertIn(
            "Hidden",
            self.command(
                "views", "custom", "--save", str(file), "--base", "0", "--title", "Local", "--issue", "X"
            ),
        )
        self.assertIn(
            "No tasks",
            self.command(
                "views",
                "empty",
                "--save",
                str(file),
                "--base",
                "0",
                "--title",
                "Unused",
                "--project",
                "Empty",
            ),
        )

    def test_validation(self):
        for text in ("oops: &x abc\nversion: *x", "x: 1\nx: 2", "x" * 16385):
            with self.assertRaises(Error):
                dashboards.parse(text)
        file = self.path.parent / "invalid.yaml"
        file.write_bytes(b"\xff")
        with self.assertRaises(Error):
            self.command("views", "--validate", str(file))
        for change in (
            dict(version=True),
            dict(title=""),
            dict(order="script"),
            dict(widgets=["issues", "issues"]),
            dict(scope={"projects": []}),
            dict(scope={"issues": ["A"] * 26}),
            dict(local_path="/tmp/private"),
        ):
            with self.assertRaises(Error):
                dashboards.validate(self.doc | change)
        store = Store(self.path)
        with closing(store.db) as db:
            store.write("X", "plan", "Sam", title="Active", now=1)
            store.write("X", "add", "Sam", name="Task", now=2)
            store.write("X", "start", "Sam", id=1, now=3)
            widgets = dashboards.render(db, "Sam", self.doc, 100000)["widgets"]
            self.assertEqual(widgets[2]["value"], {"stale": 1})
            store.write("Y", "plan", "Sam", title="Other")
            with patch.object(dashboards, "LIMIT", 25):
                for i in range(24):
                    store.write(f"A{i}", "plan", "Sam", title="Test")
                with self.assertRaises(Error):
                    dashboards.change(db, "Sam", 1, dict(op="save", base=0, id="all", definition=self.doc))
                self.assertFalse(dashboards.index(db, "Sam"))
            no_requests = self.doc | dict(widgets=["issues"])
            report = dashboards.render(db, "Sam", no_requests, 100000)
            self.assertTrue(report["widgets"][0]["value"]["more"])
            self.assertEqual(
                len(dashboards.render(db, "Sam", no_requests, 100000, 2)["widgets"][0]["value"]["items"]), 1
            )

    def test_request_cap_and_order(self):
        store = Store(self.path)
        with closing(store.db) as db:
            for key in ("A", "B"):
                store.write(key, "plan", "Sam", title="Test")
                for n in range(14):
                    store.write(key, "add", "Sam", name=f"Review {n}")
                    store.write(
                        key, "wait", "Sam", id=n + 1, detail="Review", on="Kai" if n == 0 else "Sam"
                    )
            self.command("roadmap", "B", "--priority", "P0")
            report = dashboards.render(db, "Sam", self.doc, store.clock())
            self.assertEqual(report["widgets"][1]["value"]["items"][0]["key"], "B")
            requests = report["widgets"][3]["value"]
            self.assertEqual((requests["total"], len(requests["items"])), (26, 25))
