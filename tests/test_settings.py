"""Settings give the same result from the screen, the command line, the local API and MCP."""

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

from dailies import mcp, settings, web
from dailies.tracker import Error
from tests.test_status_updates import UpdateCase

ORDER = "issue-order"
PRIORITY = settings.PRIORITY
KEY = "WEB-5"


LINK = "sightline-link"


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

    def mcp(self, name, value, issue):
        server = mcp.Server(str(self.path), "Sam", actor="Sam")
        arguments = dict(name=name, value=value) | issue
        reply = server.call(dict(name="change_setting", arguments=arguments), None)
        return json.loads(reply["content"][0]["text"])

    def one(self, name=ORDER, *args):
        return self.cli(name, *args)["settings"][0]

    def older_priorities(self, text):
        file = self.path_root.parents[1] / "priorities" / self.path_root.name / "issues.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        return file

    def test_every_setting_works_through_every_route(self):
        routes = dict(
            Screen=lambda name, value, issue: self.screen(dict(name=name, value=value) | issue),
            CLI=lambda name, value, issue: self.cli(
                name, value, *(["--issue", *issue.values()] if issue else [])
            ),
            API=lambda name, value, issue: self.api(body=dict(name=name, value=value) | issue),
            MCP=lambda name, value, issue: self.mcp(name, value, issue),
        )
        self.assertEqual(tuple(routes), settings.ROUTES)
        listed = self.cli()["settings"]
        self.assertEqual([row["name"] for row in listed], list(settings.SETTINGS))
        self.assertEqual(self.api("GET")["settings"], listed)
        for name, setting in settings.SETTINGS.items():
            saved = []
            issue = dict(issue=KEY) if setting.per_issue else {}
            for route, send in routes.items():
                (self.path_root / settings.FILE).unlink(missing_ok=True)
                for value in (*setting.values, *(["https://example.com/plan"] if setting.address else [])):
                    result = send(name, value, issue)["setting"]
                    self.assertEqual((result["value"], result["result"]), (value, "changed"))
                    page = web.view(self.path, "key=" + KEY, None, False)[2]
                    shown = page["issue"]["priority"] if issue else page["settings"][name]["value"]
                    self.assertEqual(shown, value)
                entries = settings.read(self.path_root)
                self.assertEqual({entry.pop("route") for entry in entries}, {route})
                self.assertEqual([entry.pop("at") > 0 for entry in entries], [True] * len(entries))
                saved.append(entries)
            self.assertEqual(saved[0], saved[1])
            self.assertEqual(saved[1], saved[2])
            self.assertEqual(saved[2], saved[3])

    def test_values_match_the_page(self):
        static = Path(web.__file__).with_name("static")
        page = (static / "index.html").read_text(encoding="utf-8")
        script = (static / "app.js").read_text(encoding="utf-8")
        choices = re.search("const sidebarPriorities = {(.*?)};", script)[1]
        self.assertEqual(tuple(re.findall(r"(\w+):", choices)), settings.SETTINGS[PRIORITY].values)
        for name, control in (("appearance", "appearance"), (ORDER, "sort")):
            options = re.search(f'<select id="{control}".*?</select>', page, re.S)[0]
            self.assertEqual(tuple(re.findall('value="(.*?)"', options)), settings.SETTINGS[name].values)
            self.assertIn(f'data-setting-message="{name}"', page)
        for value in settings.SETTINGS[ORDER].values:
            self.assertEqual(web.view(self.path, "sort=" + value, None, False)[0], 200)
        # A choice kept only by one browser would skip the shared layer.
        self.assertEqual(script.count("localStorage.setItem"), 2)  # The theme and Simple or Full.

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

    def test_link_to_another_tool(self):
        file = self.root / "My plan.html"
        file.write_text("<!doctype html>")
        address = file.resolve().as_uri()
        self.assertIn("a web address or an HTML file", self.command("settings", LINK))
        self.assertEqual(self.cli(LINK, str(file))["setting"]["value"], address)
        self.assertEqual(self.screen(dict(name=LINK, value=address))["setting"]["result"], "unchanged")
        message = f"Cannot open that for {LINK}. Use a web address, the path of an HTML file, or none."
        for bad in (
            "javascript:alert(1)",
            "https://",
            "http://[",
            "https://user:secret@example.com",
            "https://example.com/a b",
            "file://server/share/plan.html",
            str(self.path),
            str(self.root / "missing.html"),
            "plan\0.html",
        ):
            with self.subTest(bad=bad):
                body = dict(name=LINK, value=bad)
                self.assertEqual([self.screen(body)["error"], self.api(body=body)["error"]], [message] * 2)
        self.assertEqual(self.one(LINK)["value"], address)
        # A file that goes away later must not lock the other settings.
        file.unlink()
        self.assertEqual(self.cli(ORDER, "due")["setting"]["value"], "due")

    def test_open_a_linked_file(self):
        def click(body, **headers):
            headers = dict(X_Dailies="1", Origin="http://" + self.host) | headers
            reply = self.call("POST", body, "/api/open", **headers)
            return self.status, reply and reply["error"]

        file = self.root / "plan.html"
        file.write_text("<!doctype html>")
        self.cli("flightdeck-link", "https://example.com")
        self.cli(LINK, str(file))
        body = dict(tool="sightline")
        with patch("dailies.settings.webbrowser.open", return_value=True) as launch:
            self.assertEqual(click(body), (204, None))
            launch.assert_called_once_with(file.resolve().as_uri())
            self.assertEqual(click(body, Origin="https://example.com")[0], 403)
            for bad in ([], dict(tool="issue"), dict(tool="flightdeck"), dict(tool="dailies")):
                self.assertEqual(click(bad)[0], 409)
            launch.return_value = False
            self.assertEqual(click(body), (409, "Could not open that file."))
            file.unlink()
            self.assertIn("Cannot open that", click(body)[1])
            self.assertEqual(launch.call_count, 2)
        self.http.sample = True
        self.assertEqual(click(body)[0], 404)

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

    def test_each_issue_has_its_own_priority(self):
        self.assertIn("No issues changed", self.command("settings", PRIORITY))
        self.assertIn(
            f"{KEY} · normal → pinned", self.command("settings", PRIORITY, "pinned", "--issue", KEY)
        )
        self.assertIn("already pinned", self.command("settings", PRIORITY, "pinned", "--issue", KEY))
        self.assertIn("normal · Default", self.command("settings", PRIORITY, "--issue", "WEB-6"))
        self.cli(PRIORITY, "deprioritized", "--issue", "WEB-6")
        self.assertIn("2 issues changed", self.command("settings"))
        self.assertIn("WEB-6 · deprioritized", self.command("settings", PRIORITY))
        self.cli(PRIORITY, "--undo", "--issue", KEY)
        self.assertEqual([row["issue"] for row in self.one(PRIORITY)["issues"]], ["WEB-6"])
        self.assertEqual(len(self.cli(PRIORITY, "--history", "--issue", KEY)["history"]), 2)
        rows = self.api("GET", path=f"/api/settings?history={PRIORITY}")["history"]
        self.assertEqual([row["issue"] for row in rows], [KEY, "WEB-6", KEY])
        rows = self.api("GET", path=f"/api/settings?history={PRIORITY}&issue=WEB-6")["history"]
        self.assertEqual(len(rows), 1)
        self.assertIn(f"{KEY} · pinned → normal", self.command("settings", PRIORITY, "--history"))
        reply = self.api(body=dict(name=PRIORITY, issue=KEY, value="pinned", revision=0))
        self.assertEqual((self.status, reply["setting"]["value"]), (409, "normal"))
        self.assertIn(f"for {KEY} was changed", reply["error"])

    def test_issue_is_named_when_needed(self):
        for args, message in (
            ((PRIORITY, "pinned"), "Name the issue"),
            ((PRIORITY, "--undo"), "Name the issue"),
            ((PRIORITY, "pinned", "--issue", "NOPE-1"), "Unknown issue"),
            ((PRIORITY, "--issue", "NOPE-1"), "Unknown issue"),
            ((ORDER, "due", "--issue", KEY), "not set for each issue"),
            ((ORDER, "--issue", KEY), "not set for each issue"),
            ((ORDER, "--history", "--issue", KEY), "not set for each issue"),
            (("--issue", KEY), "Name a setting"),
        ):
            with self.subTest(args=args), self.assertRaisesRegex(Error, message):
                self.command("settings", *args)
        for issue in ("NOPE-1", "", 1):
            self.assertTrue(self.screen(dict(name=PRIORITY, issue=issue, value="pinned"))["error"])
            self.assertEqual(self.status, 400)
        self.assertFalse((self.path_root / settings.FILE).exists())

    def test_priorities_saved_earlier_are_kept(self):
        text = json.dumps({KEY: "pinned"})
        file = self.older_priorities(text)
        page = web.view(self.path, "key=" + KEY, None, False)[2]
        self.assertEqual((page["issue"]["priority"], page["issue"]["priorityRevision"]), ("pinned", 0))
        self.assertIn(f"{KEY} · pinned", self.command("settings", PRIORITY))
        self.assertEqual(self.cli(PRIORITY, "pinned", "--issue", KEY)["setting"]["result"], "unchanged")
        with self.assertRaisesRegex(Error, "nothing to undo"):
            self.command("settings", PRIORITY, "--undo", "--issue", KEY)
        self.assertEqual(self.cli(PRIORITY, "normal", "--issue", KEY)["setting"]["previous"], "pinned")
        self.assertEqual(web.view(self.path, "key=" + KEY, None, False)[2]["issue"]["priority"], "normal")
        self.assertEqual(self.cli(PRIORITY, "--undo", "--issue", KEY)["setting"]["value"], "pinned")
        self.assertEqual(file.read_text(), text)

    def test_damaged_earlier_priorities_are_reported(self):
        for text in ("{", "[]", '{"A": []}', '{"A": "x"}'):
            self.older_priorities(text)
            with self.assertRaisesRegex(Error, "sidebar priorities. Check .*issues.json"):
                self.command("settings", PRIORITY)
            page = web.view(self.path, "", None, False)[2]
            self.assertEqual((page["priorityEnabled"], "settings" in page), (False, True))

    def test_long_history_keeps_every_issue(self):
        with patch.object(settings, "MAX_HISTORY", 2):
            for value in ("pinned", "deprioritized", "pinned"):
                self.cli(PRIORITY, value, "--issue", KEY)
            self.assertEqual(len(settings.read(self.path_root)), 2)
            self.cli(PRIORITY, "pinned", "--issue", "WEB-6")
            self.assertEqual(len(settings.read(self.path_root)), 2)
            self.cli(PRIORITY, "pinned", "--issue", "BILL-1")
        self.assertEqual(len(self.one(PRIORITY)["issues"]), 3)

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
