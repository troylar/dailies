"""Personal inbox and quiet hours."""

import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import closing, redirect_stdout
from datetime import datetime
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from dailies import cli, inbox, web
from dailies.storage import Store
from dailies.tracker import Error


class Inbox(unittest.TestCase):
    def setUp(self):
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
                    "/api/inbox",
                    body=json.dumps(dict(op="profile", revision=0, zone="Asia/Manila")),
                    headers=headers,
                )
                response = connection.getresponse()
                return response.status, response.read()

        self.assertEqual(post()[0], 404)
        http.edit = True
        status, body = post()
        self.assertEqual(status, 204)
        self.assertEqual(post()[0], 409)
        report = web.view(self.path, "view=inbox", None, False)[2]
        self.assertEqual(report["profile"]["zone"], "Asia/Manila")
        with self.assertRaises(Error):
            web.view(self.path, "view=inbox", None, True)

    def test_profile(self):
        with patch("socket.socket", side_effect=AssertionError):
            self.assertIn("UTC", self.command("profile"))
            self.assertFalse(self.path.exists())
            self.assertIn(
                "SK",
                self.command(
                    "profile",
                    "--revision",
                    "0",
                    "--name",
                    "Sam Kim",
                    "--role",
                    "Lead",
                    "--quiet",
                    "21:15-07:00",
                ),
            )
            self.assertNotIn("Lead", self.command("profile", "--user", "Kai"))
            self.assertIn("Lead", self.command("profile"))
            for field, value in [
                ("name", "x" * 81),
                ("zone", "Mars/Space"),
                ("quiet", "00:00-00:00"),
                ("quiet", "23:60-24:00"),
            ]:
                with self.assertRaises(Error):
                    self.command("profile", "--revision", "1", "--" + field, value)
            with self.assertRaises(Error):
                self.command("profile", "--revision", "0", "--reset")
            self.assertNotIn("Lead", self.command("profile", "--revision", "1", "--reset"))

    def test_dst(self):
        for time, expected in [("05:30", True), ("06:30", True), ("07:00", False)]:
            at = datetime.fromisoformat("2026-11-01T" + time + "+00:00").timestamp()
            self.assertEqual(inbox.schedule("America/New_York", "01:00-02:00", at), expected)

    def test_requests(self):
        self.command("plan", "A", "Fix")
        self.command("add", "A", "Check")
        self.command("wait", "A", "1", "Review", "--on", "sam")
        self.assertIn("Needs you", self.command("inbox"))
        item = json.loads(self.command("inbox", "--json"))["items"][0]
        uid = item["id"]
        self.assertIn("task=1", item["link"])
        self.assertIn("Read", self.command("inbox", "--read", uid))
        self.assertNotIn("Review", self.command("inbox", "--filter", "unread"))
        self.assertIn("Unread", self.command("inbox", "--unread", uid))
        self.assertIn("Snoozed", self.command("inbox", "--snooze", uid))
        for args in [
            ("--minutes", "2"),
            ("--snooze", uid, "--minutes", "0"),
            ("--read", uid, "--user", "Kai"),
        ]:
            with self.assertRaises(Error):
                self.command("inbox", *args)
        store = Store(self.path)
        with closing(store.db) as db:
            now = store.clock()
            self.assertEqual(len(store.read("A").events), 3)
            self.assertEqual(inbox.query(db, "Sam", now, "snoozed")["unread"], 0)
            self.assertEqual(inbox.query(db, "Sam", now + 3601)["unread"], 1)
            inbox.update(db, "Sam", now, dict(op="profile", revision=0, quiet="22:00-07:00"))
            self.assertEqual(inbox.query(db, "Sam", 0)["alerts"], 0)
            self.assertEqual(inbox.query(db, "Sam", now + 3601, "needs-you")["items"][0]["id"], uid)
            self.assertEqual(inbox.query(db, "Sam", now + 3601, "needs-you")["unread"], 1)
            self.assertEqual(
                inbox.query(db, "Sam", now + 3601, "needs-you")["alerts"],
                0 if inbox.schedule("UTC", "22:00-07:00", now + 3601) else 1,
            )
            self.assertEqual(store.read("A").task(1).status, "waiting")
        self.command("pause", "A", "1")
        with self.assertRaises(Error):
            self.command("inbox", "--read", uid)

    def test_replies(self):
        self.command("plan", "A", "Work")
        root = json.loads(
            self.command("thread", "A", "--new", "Please check", "--text", "private question", "--json")
        )["message"]

        def reply(n):
            return json.loads(
                self.command(
                    "thread",
                    "A",
                    "--reply",
                    root,
                    "--user",
                    "Kai",
                    "--text",
                    "private message " + str(n),
                    "--request-id",
                    str(n),
                    "--json",
                )
            )["message"]

        self.assertEqual(reply(1), reply(1))
        first = json.loads(self.command("inbox", "--json"))
        self.assertNotIn("private", str(first))
        self.assertIn("Following", self.command("inbox", "--read", first["items"][0]["id"]))
        second = reply(2)
        report = json.loads(self.command("inbox", "--json"))
        self.assertEqual(report["unread"], 1)
        self.assertEqual(len(report["items"]), 1)
        self.assertIn(second, report["items"][0]["link"])
        self.command("thread", "A", "--mute", root)
        self.assertNotIn("Following", self.command("inbox"))
        self.command("thread", "A", "--follow", root, "--user", "Riley")
        self.assertIn("Following", self.command("inbox", "--user", "Riley"))
        self.assertNotIn("Following", self.command("inbox", "--user", "Kai"))

    def test_volume_and_local_time(self):
        store = Store(self.path)
        with closing(store.db) as db:
            store.write("X", "plan", "Sam", title="Queue", now=1)
            for i in range(21):
                store.write("X", "add", "Sam", name=f"Task {i}", now=2 + i)
                store.write("X", "wait", "Sam", id=i + 1, on="Sam", detail="Request", now=3 + i)
            inbox.update(
                db, "Sam", 60, dict(op="profile", zone="Asia/Manila", quiet="07:00-09:00", revision=0)
            )
            report = inbox.query(db, "Sam", 60)
            self.assertEqual((report["unread"], report["alerts"], report["more"]), (21, 0, True))
            self.assertEqual(len(report["items"]), 20)
            self.assertIn("08:00 UTC+08:00", report["items"][0]["local_at"])
            last = inbox.query(db, "Sam", 60, page=2)
            self.assertEqual([item["task"] for item in last["items"]], [1])
            self.assertEqual(inbox.query(db, "Sam", 3600)["alerts"], 21)
            for field in (dict(page=0), dict(mode="other")):
                with self.assertRaises(Error):
                    inbox.query(db, "Sam", 60, **field)
