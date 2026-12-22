"""Settings give the same result from the screen, the command line and the local API."""

import json
import os
import re
import stat
import sys
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from dailies import settings, web
from dailies.tracker import Error
from tests.test_status_updates import UpdateCase

ORDER = "issue-order"


class Settings(UpdateCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, USERPROFILE=str(self.root), DAILIES_AGENT=""))
        self.path_root = settings.location(self.path, "Sam")
        self.http = self.enterContext(web.server(self.path, 0, False))
        thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.http.shutdown)
        self.host = f"127.0.0.1:{self.http.server_port}"

    def call(self, method, body=None, path="/api/settings", **headers):
        content = body if isinstance(body, bytes | None) else json.dumps(body).encode()
        fields = {"Content-Type": "application/json"} if content is not None else {}
        fields |= {name.replace("_", "-"): value for name, value in headers.items()}
        with closing(HTTPConnection("127.0.0.1", self.http.server_port)) as client:
            client.request(method, path, body=content, headers=fields)
            reply = client.getresponse()
            text = reply.read()
        self.status = reply.status
        return json.loads(text) if reply.headers["Content-Type"] == "application/json" else None

    def screen(self, body):
        return self.call("POST", body, X_Dailies="1", Origin="http://" + self.host)

    def api(self, method="POST", body=None, path="/api/settings"):
        token = self.command("settings", "--api-token").strip()
        return self.call(method, body, path, Authorization="Bearer " + token)

    def cli(self, *args):
        return self.data("settings", *args)

    def one(self, name=ORDER):
        return self.cli(name)["settings"][0]

    def test_every_setting_works_through_every_route(self):
        routes = dict(
            Screen=lambda name, value: self.screen(dict(name=name, value=value)),
            CLI=lambda name, value: self.cli(name, value),
            API=lambda name, value: self.api(body=dict(name=name, value=value)),
        )
        self.assertEqual(tuple(routes), settings.ROUTES)
        listed = self.cli()["settings"]
        self.assertEqual([row["name"] for row in listed], list(settings.SETTINGS))
        self.assertEqual(self.api("GET")["settings"], listed)
        for name, setting in settings.SETTINGS.items():
            saved = []
            for route, send in routes.items():
                (self.path_root / settings.FILE).unlink(missing_ok=True)
                for value in setting.values:
                    result = send(name, value)["setting"]
                    self.assertEqual((result["value"], result["result"]), (value, "changed"))
                    page = web.view(self.path, "", None, False)[2]["settings"][name]
                    self.assertEqual(page["value"], value)
                entries = settings.read(self.path_root)
                self.assertEqual({entry.pop("route") for entry in entries}, {route})
                self.assertEqual([entry.pop("at") > 0 for entry in entries], [True] * len(entries))
                saved.append(entries)
            self.assertEqual(saved[0], saved[1])
            self.assertEqual(saved[1], saved[2])

    def test_values_match_the_page(self):
        static = Path(web.__file__).with_name("static")
        page = (static / "index.html").read_text(encoding="utf-8")
        script = (static / "app.js").read_text(encoding="utf-8")
        for name, control in (("appearance", "appearance"), (ORDER, "sort")):
            options = re.search(f'<select id="{control}".*?</select>', page, re.S)[0]
            self.assertEqual(tuple(re.findall('value="(.*?)"', options)), settings.SETTINGS[name].values)
            self.assertIn(f'data-setting-message="{name}"', page)
        for value in settings.SETTINGS[ORDER].values:
            self.assertEqual(web.view(self.path, "sort=" + value, None, False)[0], 200)
        # A choice kept only by one browser would skip the shared layer.
        self.assertEqual(script.count("localStorage.setItem"), 1)

    def test_repeat_changes_nothing(self):
        self.cli(ORDER, "due")
        before = (self.path_root / settings.FILE).read_bytes()
        self.assertEqual(self.cli(ORDER, "due")["setting"]["result"], "unchanged")
        # A lost reply can be retried with the revision that was current at first.
        self.assertEqual(
            self.api(body=dict(name=ORDER, value="due", revision=0))["setting"]["result"], "unchanged"
        )
        self.assertEqual((self.path_root / settings.FILE).read_bytes(), before)
        self.assertIn("already due", self.command("settings", ORDER, "due"))

    def test_choosing_the_default_is_a_choice(self):
        self.assertIn("recent · Default", self.command("settings", ORDER))
        self.assertEqual(self.cli(ORDER, "recent")["setting"]["result"], "changed")
        self.assertNotIn("Default", self.command("settings", ORDER))

    def test_undo_keeps_history(self):
        with self.assertRaisesRegex(Error, "nothing to undo"):
            self.command("settings", ORDER, "--undo")
        self.assertIn("has not been changed", self.command("settings", ORDER, "--history"))
        self.assertIn("recent → due", self.command("settings", ORDER, "due"))
        self.cli("appearance", "dark")
        with patch.dict(os.environ, DAILIES_AGENT="Helper"):
            self.assertIn("due → recent", self.command("settings", ORDER, "--undo"))
        self.assertEqual(self.one()["value"], "recent")
        self.assertEqual(self.one("appearance")["value"], "dark")
        rows = self.cli(ORDER, "--history")["history"]
        self.assertEqual(
            [(row["actor"], row.get("undoes")) for row in rows], [("Helper", 1), ("Sam", None)]
        )
        self.assertEqual(self.api("GET", path=f"/api/settings?history={ORDER}")["history"], rows)
        self.assertRegex(
            self.command("settings", ORDER, "--history"), r"due → recent · Helper · CLI · Undo"
        )

    def test_api_undo_cannot_run_twice(self):
        self.cli(ORDER, "due")
        self.assertIn("Send the current revision", self.api(body=dict(name=ORDER, undo=True))["error"])
        self.assertIn(
            "Send the current revision", self.api(body=dict(name=ORDER, undo=True, revision=None))["error"]
        )
        self.assertEqual(self.one()["value"], "due")
        body = dict(name=ORDER, undo=True, revision=1)
        self.assertEqual(self.api(body=body)["setting"]["value"], "recent")
        self.assertEqual(self.api(body=body)["setting"]["value"], "recent")
        self.assertEqual((self.status, len(settings.read(self.path_root))), (409, 2))

    def test_older_edit_is_refused(self):
        self.cli(ORDER, "due")
        for send in (self.screen, lambda body: self.api(body=body)):
            reply = send(dict(name=ORDER, value="project", revision=0))
            self.assertEqual((self.status, reply["setting"]["value"]), (409, "due"))
        with self.assertRaisesRegex(settings.Conflict, "changed to due first"):
            self.command("settings", ORDER, "project", "--revision", "0")
        self.assertEqual(self.one()["revision"], 1)

    def test_preview_saves_nothing(self):
        self.assertIn("Preview only", self.command("settings", ORDER, "due", "--preview"))
        self.assertEqual(
            self.api(body=dict(name=ORDER, value="due", preview=True))["setting"]["value"], "due"
        )
        self.assertFalse((self.path_root / settings.FILE).exists())

    def test_invalid_values_get_the_same_answer(self):
        message = (
            "Unknown value for issue-order. Choose recent, roadmap, priority, start, due, oldest, project."
        )
        with self.assertRaises(Error) as caught:
            self.command("settings", ORDER, "newest")
        body = dict(name=ORDER, value="newest")
        answers = [str(caught.exception), self.screen(body)["error"], self.api(body=body)["error"]]
        self.assertEqual(answers, [message] * 3)
        for bad in (
            [],
            dict(name=ORDER),
            dict(name=ORDER, value=None),
            dict(name=ORDER, value="due", undo=True, revision=0),
            dict(name=ORDER, value="due", revision=True),
            dict(name=ORDER, value="due", extra=1),
            dict(name="nope", value="due"),
            dict(value="due"),
            b"{",
            b"x" * 5000,
        ):
            self.assertTrue(self.api(body=bad)["error"])
            self.assertEqual(self.status, 400)
        self.api("GET", path="/api/settings?history=nope")
        self.assertEqual(self.status, 400)
        self.assertFalse((self.path_root / settings.FILE).exists())

    def test_command_options(self):
        for args in (
            ("--undo",),
            ("--history",),
            (ORDER, "due", "--history"),
            (ORDER, "--api-token"),
            (ORDER, "--preview"),
            (ORDER, "--revision", "1"),
            ("nope",),
        ):
            with self.assertRaises(Error):
                self.command("settings", *args)

    def test_access(self):
        body = dict(name=ORDER, value="due")
        page = dict(X_Dailies="1")
        for headers, expected in (
            ({}, 401),
            (page, 401),
            (dict(Authorization="Bearer "), 401),
            (dict(Authorization="Bearer wrong"), 401),
            (page | dict(Origin="https://example.com"), 403),
            (dict(Origin="null"), 403),
            (page | dict(Host="example.com"), 403),
        ):
            for enabled in (False, True):
                if enabled:
                    self.command("settings", "--api-token")
                self.call("POST", body, **headers)
                self.assertEqual(self.status, expected)
            self.command("settings", "--api-off")
        self.call("GET")
        self.assertEqual(self.status, 401)
        self.assertEqual(len(self.call("GET", **page)["settings"]), len(settings.SETTINGS))
        token = self.cli("--api-token")["token"]
        self.assertEqual(self.cli("--api-token")["token"], token)
        file = self.path_root / settings.TOKEN
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)
        # The token does not let another website in.
        self.call("POST", body, Authorization="Bearer " + token, Origin="https://example.com")
        self.assertEqual(self.status, 403)
        self.assertIsNone(self.cli("--api-off")["token"])
        self.assertFalse(file.exists())
        self.assertFalse((self.path_root / settings.FILE).exists())

    def test_two_writers(self):
        start = threading.Barrier(2)
        values = settings.SETTINGS[ORDER].values

        def write(offset):
            start.wait()
            for index in range(20):
                value = values[(index * 2 + offset) % len(values)]
                settings.change(self.path_root, ORDER, value, route="CLI", actor=str(offset))

        writers = [threading.Thread(target=write, args=(offset,)) for offset in (0, 1)]
        for writer in writers:
            writer.start()
        for writer in writers:
            writer.join()
        entries = settings.read(self.path_root)
        self.assertEqual([entry["revision"] for entry in entries], list(range(1, len(entries) + 1)))
        for before, after in zip(entries, entries[1:], strict=False):
            self.assertEqual(after["previous"], before["value"])

    def test_long_history_keeps_other_settings(self):
        self.cli("appearance", "dark")
        with patch.object(settings, "MAX_HISTORY", 3):
            for value in ("due", "start", "due", "start"):
                self.cli(ORDER, value)
        self.assertEqual(len(self.cli(ORDER, "--history")["history"]), 3)
        self.assertEqual((self.one("appearance")["value"], self.one()["revision"]), ("dark", 5))

    def test_page_refreshes_only_after_a_change(self):
        with patch("dailies.web.time.time", return_value=1797253200):
            for query, value in (("", "due"), ("view=team", "start")):
                with self.subTest(query=query):
                    _, tag, _ = web.view(self.path, query, None, False)
                    self.assertEqual(web.view(self.path, query, tag, False)[0], 304)
                    self.cli(ORDER, value)
                    status, _, data = web.view(self.path, query, tag, False)
                    self.assertEqual((status, data["settings"][ORDER]["value"]), (200, value))

    def test_damaged_file_is_kept(self):
        self.cli(ORDER, "due")
        file = self.path_root / settings.FILE
        for text in ("{", "[]", '{"history": [{"name": "issue-order", "value": "x", "revision": 1}]}'):
            file.write_text(text)
            with self.assertRaisesRegex(Error, "Check .*settings.json"):
                self.command("settings", ORDER, "start")
            self.assertEqual(file.read_text(), text)
            self.assertNotIn("settings", web.view(self.path, "", None, False)[2])

    def test_nothing_reaches_the_tracker(self):
        before = self.rows()
        self.cli(ORDER, "due")
        self.assertEqual(self.rows(), before)

    def test_where_settings_are_unavailable(self):
        with self.assertRaisesRegex(Error, "Create an issue first"):
            settings.location(self.root / "missing.db", "Sam")
        with patch("dailies.settings.vault.selected", return_value=True):
            with self.assertRaisesRegex(Error, "protected workspaces"):
                self.command("settings")
            self.call("GET", X_Dailies="1")
            self.assertEqual(self.status, 404)
        for query in ("", "view=team"):
            self.assertNotIn("settings", web.view(self.path, query, None, True)[2])
        status, _, data = web.view(self.root / "missing.db", "view=team", None, False)
        self.assertEqual((status, "settings" in data), (200, False))

    def test_people_have_their_own(self):
        self.cli(ORDER, "due")
        with patch.dict(os.environ, DAILIES_USER="Priya"):
            self.assertEqual(self.one()["value"], "recent")
        self.assertEqual(settings.location(self.path, "sam"), self.path_root)


if __name__ == "__main__":
    unittest.main()
