"""Reading positions are personal, durable, and independent of issue writes."""

import json
import tempfile
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from dailies import seen, web
from dailies.storage import Store
from dailies.tracker import Error


class SinceLastLook(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=home))
        self.enterContext(patch("dailies.web.local_user", return_value="Riley"))
        self.path = home / "work.db"
        self.writer = Store(self.path, clock=lambda: 100000)
        self.addCleanup(self.writer.db.close)
        self.writer.write("A", "plan", "Riley", title="Invite")
        self.writer.write("B", "plan", "Riley", title="Search")
        self.source = self.writer.db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
        self.root = seen.folder(self.path, self.source, "Riley")

    def view(self, key="A"):
        return web.view(self.path, "key=" + key, None, False)[2]

    def cursor(self):
        return dict(self.view()["issue"]["catchup"], key="A")

    def ack(self, cursor):
        seen.acknowledge(self.path, "Riley", cursor)

    def test_personal_marker_and_snapshot_races(self):
        first = self.cursor()
        self.assertTrue(first["first"])
        self.assertFalse(self.root.exists())
        self.writer.origin = "Claude Code · CLI"
        self.writer.write("A", "add", "Claude", user="Riley", name="Review invite")
        self.ack(first)
        self.assertTrue(self.view()["rows"][0]["unread"])
        second = self.cursor()
        self.assertEqual(second["total"], 1)
        self.assertEqual(second["highlights"][0]["origin"], "Claude Code · CLI")
        self.ack(dict(second, first=True))
        self.assertEqual(self.cursor(), second)
        self.writer.origin = "Codex · CLI"
        self.writer.write("A", "done", "Codex", user="Riley", id=1)
        self.ack(second)
        self.ack(first)
        third = self.cursor()
        self.assertEqual(third["counts"], {"Completed": 1})
        self.assertEqual(third["highlights"][0]["actor"], "Riley / Codex")
        self.assertTrue(self.view("B")["issue"]["catchup"]["first"])
        with patch("dailies.web.local_user", return_value="Sam"):
            self.assertTrue(self.cursor()["first"])
        with self.assertRaises(Error):
            self.ack(dict(third, key="B"))
        with self.assertRaises(Error):
            seen.acknowledge(self.path, "Sam", third)
        with self.assertRaises(Error):
            self.ack(dict(third, seq=True))
        with self.assertRaises(Error):
            self.ack(None)
        before = self.writer.latest_sequence()
        tag = web.view(self.path, "key=A", None, False)[1]
        self.ack(third)
        self.assertEqual(self.writer.latest_sequence(), before)
        self.assertEqual(web.view(self.path, "key=A", tag, False)[0], 200)
        self.assertFalse(self.view()["rows"][0]["unread"])
        self.assertEqual(self.cursor()["total"], 0)
        self.assertNotIn("Riley", (self.root / seen.digest("A")).read_text())

    def test_heartbeat_and_noisy_history(self):
        self.writer.write("A", "begin", "Claude", name="build", lane="factory")
        self.ack(self.cursor())
        self.writer.write("A", "pulse", "Claude", name="build", lane="factory")
        self.assertFalse(self.view()["rows"][0]["unread"])
        self.assertEqual(self.cursor()["total"], 0)
        self.writer.write("A", "pr", "Codex", ref="org/repo#4", status="open")
        for i in range(12):
            self.writer.write("A", "note", "Codex", detail=str(i))
        self.writer.write("A", "pulse", "Claude", name="build", lane="factory")
        self.assertTrue(self.view()["rows"][0]["unread"])
        changes = self.cursor()
        self.assertEqual(changes["total"], 13)
        self.assertEqual(changes["highlights"][-1]["text"], "org/repo#4 · open")
        self.assertEqual(changes["highlights"][0]["text"], "11")
        f = self.writer.read("A")
        f.events.append(dict(at=1, kind="record", actor="Claude", native=True, detail="Tests started"))
        summary = seen.summarize(f, 0, 0)
        self.assertEqual(summary["counts"]["Tool events"], 1)
        self.assertLessEqual(len(summary["highlights"]), 5)

    def test_catchup_uses_readable_receipt_labels_and_omits_payloads(self):
        self.ack(self.cursor())
        for topic in ("dailies.repository.v1", "dailies.preflight.v1"):
            self.writer.write("A", "record", "Riley", topic=topic, payload={"raw": "private data"})
        change = self.cursor()
        self.assertEqual([e["label"] for e in change["highlights"]], ["Preflight", "Repository"])
        self.assertNotIn("private data", json.dumps(change))

    def test_missing_checkpoint_and_replaced_history(self):
        self.ack(self.cursor())
        path = self.root / seen.digest("A")
        path.write_text(json.dumps([True, 1, ""]))
        self.assertIsNone(seen.marker(self.root, "A"))
        path.write_text(json.dumps([1, 1, "previous history"]))
        changed = self.cursor()
        self.assertTrue(changed["reset"])
        self.ack(changed)
        self.assertEqual(self.cursor()["total"], 0)

    def test_read_only_http_and_demo_boundary(self):
        http = self.enterContext(web.server(self.path, 0, False))
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(http.shutdown)
        host = f"127.0.0.1:{http.server_port}"

        def post(origin="http://" + host):
            headers = {"X-Dailies": "1", "Origin": origin, "Content-Type": "application/json"}
            with closing(HTTPConnection(host, timeout=5)) as client:
                client.request("POST", "/api/seen", json.dumps(self.cursor()), headers)
                return client.getresponse().status

        self.assertEqual(post("http://example.org"), 403)
        self.assertEqual(post(), 204)
        http.sample = True
        self.assertEqual(post(), 404)
        self.assertEqual(self.writer.latest_sequence(), 2)
