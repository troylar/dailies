"""Local discussion checks."""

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

from dailies import cli, discussions, web
from dailies.storage import Store
from dailies.tracker import Error


class Discussions(unittest.TestCase):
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

    def test_thread(self):
        self.command("plan", "A", "Verify")
        self.command("add", "A", "Inspect")
        self.command("plan", "B", "Other")
        self.assertEqual(json.loads(self.command("thread", "A", "--json"))["items"], [])
        args = [
            "thread",
            "A",
            "--new",
            "Receipt",
            "--task",
            "1",
            "--text",
            "private body",
            "--request-id",
            "key",
            "--json",
        ]
        root = json.loads(self.command(*args))["message"]
        self.assertTrue(json.loads(self.command(*args))["duplicate"])
        self.assertIn("Receipt", self.command("thread", "A"))
        self.assertIn("private body", self.command("thread", "A", "--show", root))
        self.assertIn("Local discussion", self.command("thread", "A", "--follow", root))
        store = Store(self.path)
        self.addCleanup(store.db.close)
        self.assertNotIn("private body", json.dumps(store.read("A").events))
        self.assertEqual(len(store.read("A").events), 3)
        self.assertEqual(discussions.read(store.db, "A", "Other", root)["thread"]["subscription"], "reset")

        def post(**fields):
            return web.edit_thread(
                self.path, dict(key="A", op="reply", target=root, text="Checked") | fields
            )["message"]

        for bad in [
            dict(key="B"),
            dict(text=" "),
            dict(task=1),
            dict(op="new", task=3),
            dict(request_id="!"),
            dict(op="new", file="missing"),
        ]:
            with self.assertRaises(Error):
                post(**bad)
        with self.assertRaises(Error):
            self.command(*[a if a != "private body" else "different" for a in args])
        parent = root
        for _ in range(8):
            parent = post(target=parent)
        with self.assertRaises(Error):
            post(target=parent)
        for _ in range(12):
            last = post()

        def read(params):
            return web.view(self.path, "view=thread&message=" + last + params, None, False)[2]

        self.assertEqual(read("")["page"], 2)
        self.assertTrue(read("&page=1")["more"])
        self.assertEqual(read("")["ancestors"][0]["id"], root)
        self.command("thread", "A", "--resolve", last)
        self.assertIn("Resolved", self.command("thread", "A", "--show", last))
        with self.assertRaises(Error):
            post()
        self.command("thread", "A", "--reopen", root)
        self.assertFalse(read("")["thread"]["closed"])

    def test_file(self):
        self.command("plan", "A", "File")
        sample = self.path.parent / "report.txt"
        sample.write_text("evidence")
        uid = json.loads(self.command("attach", "A", "--add", str(sample), "--json"))["payload"][
            "attachment"
        ]
        self.command("thread", "A", "--new", "Evidence", "--file", uid, "--text", "Check this")
        with self.assertRaisesRegex(Error, "discussion cites"):
            self.command("attach", "A", "--remove", uid)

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
                    "/api/thread",
                    body=json.dumps(dict(key="A", op="new", target="Question", text="Check?")),
                    headers=headers,
                )
                response = connection.getresponse()
                return response.status, response.read()

        self.assertEqual(post()[0], 404)
        http.edit = True
        status, body = post()
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["action"], "new")

    def test_correction(self):
        self.command("plan", "A", "File")
        post = ["thread", "A", "--new", "Review", "--text", "One", "--request-id", "r1", "--json"]
        uid = json.loads(self.command(*post))["message"]
        self.command("thread", "A", "--reply", uid, "--text", "Hello")
        self.assertIn("1 reply", self.command("thread", "A"))
        args = ["thread", "A", "--correct", uid, "--reason", "Typo", "--revision", "1", "--text", "Two"]
        self.command(*args)
        self.assertTrue(json.loads(self.command(*post))["duplicate"])
        self.assertIn("Typo", self.command("thread", "A", "--show", uid))
        with self.assertRaises(Error):
            self.command(*args)
        web.edit_thread(
            self.path, dict(key="A", op="correct", target=uid, text="Three", reason="Another", revision=2)
        )
        data = json.loads(self.command("thread", "A", "--show", uid, "--json"))
        self.assertEqual(data["thread"]["revision"], 3)
        self.assertEqual(data["thread"]["text"], "Three")
        with closing(Store(self.path).db) as db:
            self.assertEqual(
                db.execute("SELECT body FROM messages WHERE id=?", (uid,)).fetchone(), ("One",)
            )
            self.assertEqual(
                db.execute("SELECT body FROM message_changes ORDER BY revision").fetchall(),
                [("Two",), ("Three",)],
            )

    def test_multiline_messages_and_corrections_preserve_paragraphs(self):
        self.command("plan", "A", "Read feedback")
        initial = "First paragraph.\r\n\r\nSecond paragraph."
        uid = json.loads(self.command("thread", "A", "--new", "Review", "--text", initial, "--json"))[
            "message"
        ]
        text = "First paragraph.\n\nSecond paragraph."
        self.assertEqual(
            json.loads(self.command("thread", "A", "--show", uid, "--json"))["thread"]["text"], text
        )
        revised = "Updated paragraph.\n\nA second point."
        self.command(
            "thread",
            "A",
            "--correct",
            uid,
            "--revision",
            "1",
            "--reason",
            "Clarify",
            "--text",
            revised,
        )
        self.assertEqual(
            json.loads(self.command("thread", "A", "--show", uid, "--json"))["thread"]["text"], revised
        )
        for invalid in (" \n ", "Control\x1b[0m", "x" * 2001):
            with self.assertRaises(Error):
                self.command("thread", "A", "--reply", uid, "--text", invalid)
        with self.assertRaisesRegex(Error, "Enter a message"):
            self.command("thread", "A", "--reply", uid)
