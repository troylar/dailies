"""Explicit, in-memory Portfolio comparisons on the local read-only server."""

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

import yaml

from dailies import cli, web
from dailies.milestones import Project
from dailies.storage import Store


class WebCompare(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "sample.db"
        writer = Store(self.path)
        self.addCleanup(writer.db.close)
        web.milestone_demo(writer)
        self.view = Project(writer, "Portal")
        self.plan = self.view.run("export")
        self.http = self.enterContext(web.server(self.path, 0, False))
        thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.http.shutdown)
        self.headers = {
            "Origin": f"http://127.0.0.1:{self.http.server_port}",
            "X-Dailies": "1",
            "Content-Type": "application/json",
        }

    def post(self, payload, status=200, **headers):
        with closing(HTTPConnection(*self.http.server_address, timeout=5)) as client:
            client.request("POST", "/api/milestones/compare", json.dumps(payload), self.headers | headers)
            response = client.getresponse()
            raw = response.read()
            self.assertEqual(response.status, status, raw)
            if status in (200, 409):
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                return json.loads(raw)

    def test_cli_parity(self):
        self.view.store.write("WEB-14", "note", "planner", detail="No change", check_in=True)
        self.plan["milestones"][0]["name"] = "Changed & proposed"
        history = self.view.run("history")
        source = yaml.safe_dump(self.plan)
        path = self.path.with_suffix(".yaml")
        path.write_text(source, encoding="utf-8")
        for releases in ([], ["profile", "access"]):
            with (
                patch.dict(os.environ, DAILIES_DB=str(self.path)),
                redirect_stdout(io.StringIO()) as output,
            ):
                cli.main(
                    [
                        "milestones",
                        "compare",
                        "Portal",
                        "--from",
                        str(path),
                        "--json",
                        *[token for uid in releases for token in ("--release", uid)],
                    ]
                )
            payload = dict(project="Portal", proposal=source, releases=releases)
            self.assertEqual(self.post(payload), json.loads(output.getvalue()))
        self.assertEqual(self.view.run("history"), history)
        self.assertNotIn("Changed & proposed", json.dumps(self.view.run("show")))

    def test_local_boundaries(self):
        payload = dict(project="Portal", proposal=yaml.safe_dump(self.plan), releases=[])
        self.post(payload, 403, Origin="https://example.invalid")
        self.post(payload, 403, **{"X-Dailies": "0"})
        self.post(payload, 403, Host="localhost")
        for bad in (
            None,
            dict(payload, path="private"),
            dict(payload, releases=[[]]),
            dict(payload, proposal="private" * (150000)),
            dict(payload, proposal="not: [valid"),
            dict(payload, project="private"),
            dict(payload, proposal=yaml.safe_dump(dict(self.plan, base="stale"))),
        ):
            message = self.post(bad, 409)
            self.assertNotIn("private", str(message))
            self.assertIn("fresh plan", message["error"])
        self.assertEqual(self.post(payload)["project"], "Portal")
        self.http.sample = True
        self.post(payload, 404)

    def test_missing_workspace(self):
        path = self.path.with_name("missing.db")
        with self.assertRaises(sqlite3.OperationalError):
            web.compare_plan(path, dict(project="Portal", proposal="{}", releases=[]))
        self.assertFalse(path.exists())
