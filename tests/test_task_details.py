"""Task clocks, evidence, explicit requests and per-launch attribution."""

import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from dailies import assistants, cli, web
from dailies.storage import Store
from dailies.tracker import IDLE, Error, web_url


class Details(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve() / "work.db"
        self.enterContext(
            patch.dict(
                os.environ,
                DAILIES_DB=str(self.path),
                DAILIES_USER="Troy",
                DAILIES_AGENT="",
                DAILIES_FEATURE="",
                DAILIES_SESSION="",
                DAILIES_ORIGIN="",
                DAILIES_CONFIG="",
                DAILIES_TEAM="",
            )
        )
        self.cmd("plan", "A", "Invite")
        self.cmd("add", "A", "Screen")

    def cmd(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            cli.main(args)
        return output.getvalue()

    def view(self, query="key=A"):
        return web.view(self.path, query, None, False)[2]

    def test_issue_attachments_are_not_pr_or_identity_references(self):
        target = "https://github.com/org/repo/issues/23"
        self.cmd("link", "A", "org/repo#23", "--task", "1", "--kind", "issue")
        self.cmd("link", "A", target, "--kind", "issue", "--label", "Spec #23")
        jira = "https://jira.example.org/browse/OPS-7"
        self.cmd("link", "A", jira, "--kind", "issue")
        issue = self.view()["issue"]
        self.assertEqual(issue["tasks"][0]["links"], [dict(url=target, category="issue", label="")])
        self.assertEqual(
            issue["links"],
            [
                dict(url=target, category="issue", label="Spec #23"),
                dict(url=jira, category="issue", label=""),
            ],
        )
        self.assertIn(target, self.cmd("show", "A"))
        saved = json.loads(self.cmd("show", "A", "--json"))
        self.assertEqual(saved["tasks"][0]["links"], issue["tasks"][0]["links"])
        self.assertFalse(saved["refs"])
        self.assertFalse(saved["prs"])
        for invalid in (
            target,
            "org/repo#0",
            "../repo#2",
            "org/..#1",
            "https://name@example.org",
            "https://jira.example.org:abc/browse/T-1",
            "https://jira.example.org:65536/browse/T-1",
        ):
            with self.assertRaises(Error):
                self.cmd("link", "A", invalid, "--task", "1", "--kind", "issue")
        self.assertEqual(issue["revision"], 5)
        self.assertEqual(self.view()["issue"]["revision"], issue["revision"])
        self.cmd("link", "A", "org/repo#24", "--task", "1")
        self.assertEqual(
            self.view()["issue"]["tasks"][0]["links"][-1]["url"], "https://github.com/org/repo/pull/24"
        )

    def test_evidence(self):
        self.assertIsNone(web_url("https://["))
        self.cmd("link", "A", "https://example.org/issue")
        self.cmd("link", "A", "org/repo#23", "--task", "1", "--kind", "pr")
        self.cmd(
            "--origin",
            "Pipeline",
            "link",
            "A",
            "https://example.org/build",
            "--kind",
            "build",
            "--label",
            "CI",
        )
        self.cmd("done", "A", "1")
        view = self.view()["issue"]
        self.assertEqual(view["links"][-1]["label"], "CI")
        terminal = self.cmd("show", "A")
        self.assertIn("CI · https://example.org/build", terminal)
        self.assertIn("https://github.com/org/repo/pull/23", terminal)
        self.assertEqual(view["events"][1]["origin"], "Pipeline")
        task = view["tasks"][0]
        self.assertIsNone(task["started"])
        self.assertIsNotNone(task["finished"])
        self.assertEqual(task["links"][0]["url"], "https://github.com/org/repo/pull/23")
        self.assertFalse(view["prs"])
        for ref in (
            "org/repo#23",
            "javascript:void(0)",
            "https://user@example.org/",
            "https://example.org/a b",
        ):
            with self.assertRaises(Error):
                self.cmd("link", "A", ref, "--task", "1")

    def test_requests(self):
        self.cmd("plan", "B", "Settings")
        self.cmd("add", "B", "Review")
        self.cmd("wait", "B", "1", "Confirm copy", "--on", "Morgan")
        self.cmd("wait", "A", "1", "Check sign-in", "--on", "me")
        self.assertIn("TASK WAITS", self.cmd("activity", "A"))
        self.assertEqual([a["key"] for a in json.loads(self.cmd("attention", "--mine", "--json"))], ["A"])
        view = self.view("mine=1&key=B")
        self.assertEqual((view["waitingCount"], view["count"], view["issue"]["key"]), (1, 1, "A"))
        self.assertEqual(view["issue"]["requests"][0]["on"], "Troy")
        self.cmd("add", "A", "Independent tests")
        self.cmd("start", "A", "2")
        row = self.view("mine=1")["rows"][0]
        self.assertTrue(row["running"] and row["mine"])
        self.cmd("pause", "A", "2")
        self.assertFalse(self.view("mine=1")["rows"][0]["running"])
        with self.assertRaisesRegex(Error, "Already waiting"):
            self.cmd("wait", "A", "1", "Check sign-in", "--on", "me")
        self.cmd("pause", "A", "1")
        self.assertEqual(self.view("mine=1")["count"], 0)
        self.assertIn("waited", self.view()["issue"]["events"][0]["text"])
        self.assertIsNone(self.view()["issue"]["tasks"][0]["paused_at"])
        self.assertIn("Check sign-in", self.cmd("activity", "A"))

    def test_wait_identity_and_selection_across_pages(self):
        self.cmd("wait", "A", "1", "Check copy")
        with self.assertRaisesRegex(Error, "Already waiting"):
            self.cmd("wait", "A", "1", "Check copy")
        self.cmd("wait", "A", "1", "Check copy", "--on", "me")
        with self.assertRaisesRegex(Error, "Already waiting"):
            self.cmd("wait", "A", "1", "Check copy", "--on", "troy")
        self.assertEqual(len(self.view()["issue"]["tasks"][0]["waits"]), 2)
        self.cmd("plan", "B", "Settings")
        self.cmd("add", "B", "Review")
        self.cmd("wait", "B", "1", "Check copy", "--on", "me")
        with patch.object(web, "PAGE_SIZE", 1):
            view = self.view("mine=1&key=A")
            self.assertEqual(view["rows"][0]["key"], "B")
            self.assertEqual(view["issue"]["key"], "A")
            self.assertEqual(self.view("mine=1&key=A&q=Settings")["issue"]["key"], "B")

            self.cmd("start", "A", "1")
            view = self.view("mine=1&key=A&page=1")
            self.assertEqual((view["page"], view["issue"]["key"]), (0, "B"))

    def test_open_wait_survives_later_resolutions(self):
        self.cmd("add", "A", "Build")
        self.cmd("wait", "A", "1", "Approve the design")
        self.cmd("wait", "A", "2", "Waiting for build")
        self.cmd("start", "A", "2")
        with patch.object(web.web_activity, "ATTEMPTS_PER_LANE", 1):
            lane = self.view("view=activity")["activity"]["lanes"][0]
            self.assertEqual(lane["omitted"], 1)
            self.assertEqual(lane["attempts"][-1]["outcome"], "waiting")

    def test_days_away(self):
        self.cmd("add", "A", "QA")
        store = Store(self.path)
        with closing(store.db):
            base = store.clock()

            def change(t, action, id=1, **kwargs):
                store.write("A", action, "Troy", user="Troy", id=id, now=base + t, **kwargs)

            change(0, "start")
            change(12, "wait", detail="Feedback")
            change(30, "start")
            change(40, "wait", detail="Merge", on="Troy")
            change(50, "wait", 2, detail="Build")
            with patch("dailies.web.time.time", return_value=base + 3 * 86400):
                activity = self.view("view=activity&hours=1")["activity"]
                self.assertEqual(activity["waitElapsed"], 3600)
                self.assertEqual(len(activity["lanes"][0]["attempts"]), 2)
                task = self.view()["issue"]["tasks"][0]
                self.assertEqual(task["waits"][-1]["seconds"], 3 * 86400 - 40)
                self.assertEqual(task["seconds"], 22)
            change(3 * 86400, "start")
            with patch("dailies.web.time.time", return_value=base + 3 * 86400 + IDLE + 1):
                task = self.view()["issue"]["tasks"][0]
                self.assertEqual((task["status"], task["seconds"]), ("stale", 22 + IDLE))
                self.assertEqual(task["started"], base)

    def test_pickup_across_tools(self):
        self.cmd("session", "A", "start", "first", "--agent", "Claude")
        self.cmd("note", "A", "Check the new branch", "--agent", "Claude")
        self.cmd("session", "A", "handoff", "first", "--agent", "Claude", "--note", "Verify UI")
        self.assertEqual(self.view()["issue"]["pickup"]["sessions"][0]["reason"], "Verify UI")
        self.cmd("session", "A", "start", "second", "--agent", "Codex", "--from", "first")
        self.cmd("start", "A", "1", "--agent", "Codex")
        self.cmd("pause", "A", "1", "--agent", "Codex")
        self.cmd("begin", "A", "tests", "--agent", "Codex", "--task", "1")
        self.cmd("end", "A", "tests", "ok", "--agent", "Codex")
        head = "a" * 40
        self.cmd(
            "pr",
            "A",
            "org/repo#12",
            "open",
            "--agent",
            "Codex",
            "--task",
            "1",
            "--head",
            head,
            "--title",
            "Update navigation",
            "--note",
            "Check keyboard order.",
        )
        now = self.view()["issue"]["at"]
        with patch("dailies.web.time.time", return_value=now + 3 * 86400):
            pickup = self.view()["issue"]["pickup"]
            self.assertEqual([s["status"] for s in pickup["sessions"]], ["stale"])
            self.assertEqual([e["kind"] for e in pickup["highlights"]], ["pr", "end", "pause", "note"])
            change, step, task, note = pickup["highlights"]
            self.assertEqual((change["title"], change["outcome"]), ("org/repo#12", "open"))
            self.assertEqual(change["url"], "https://github.com/org/repo/pull/12")
            self.assertEqual((step["title"], step["context"], step["outcome"]), ("tests", "default", "ok"))
            self.assertEqual(task["title"], "#1 Screen")
            self.assertIn("Check the new branch", note["text"])
            timeline = self.view()["issue"]["events"]
            self.assertEqual(timeline[0]["position"], change["position"])
            self.assertEqual(timeline[0]["url"], change["url"])
            for event in (timeline[0], change):
                self.assertEqual(event["head"], head)
                self.assertEqual(event["tasks"], [1])
                self.assertEqual(event["detail"], "Update navigation\n\nCheck keyboard order.")
                self.assertIn("Check keyboard order.", event["text"])
            started = next(event for event in timeline if event["kind"] == "begin")
            self.assertEqual(started["tasks"], [1])

    def test_reassignment_explains_previous_wait(self):
        store = Store(self.path)
        with closing(store.db):
            now = store.clock()
            store.write("A", "wait", "Troy", user="Troy", id=1, detail="Review", now=now)
            store.write("A", "wait", "Troy", user="Troy", id=1, detail="Approve", on="Riley", now=now + 30)
        update = self.view()["issue"]["events"][0]
        self.assertEqual(update["label"], "Waiting on Riley")
        self.assertEqual(update["detail"], "Approve · Previous wait ended after 30.0s")
        self.assertIn("previous wait ended after 30.0s", update["text"])

    def test_editor(self):
        http = self.enterContext(web.server(self.path, 0, False))
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(http.shutdown)
        host = f"127.0.0.1:{http.server_port}"
        headers = {"Origin": "http://" + host, "X-Dailies": "1", "Content-Type": "application/json"}

        def request(body=None, **overrides):
            with closing(HTTPConnection(host, timeout=4)) as connection:
                connection.request(
                    "GET" if body is None else "POST",
                    "/api/work" if body is None else "/api/task",
                    body=body,
                    headers={**headers, **overrides},
                )
                response = connection.getresponse()
                return response.status, response.read()

        def post(**props):
            return request(
                json.dumps(dict({"key": "A", "task": 1, "action": "start", "revision": 2}, **props))
            )[0]

        self.assertEqual(post(), 404)
        http.edit = True
        self.assertTrue(json.loads(request()[1])["editable"])
        self.assertEqual(request("{}", Origin="http://example.org")[0], 403)
        self.assertEqual(request("{")[0], 409)
        self.assertEqual(post(action="done"), 409)
        self.assertEqual(post(action="wait", reason=" "), 409)
        self.assertEqual(post(task=True), 409)
        self.assertEqual(post(), 204)
        self.assertEqual(post(action="pause"), 409)
        self.assertEqual(post(action="wait", revision=3, reason="Check copy", on="Troy"), 204)
        self.assertEqual(post(action="pause", revision=4), 204)
        self.assertEqual(post(action="link", revision=5, task=None, url="https://example.org"), 204)
        self.assertEqual(self.view()["issue"]["events"][0]["origin"], "Web")
        link = dict(action="link", category="issue", url="org/repo#23", label="Spec #23")
        self.assertEqual(post(**link, revision=5), 409)
        self.assertEqual(post(**link, revision=6), 204)
        self.assertEqual(post(**link, revision=7), 409)
        self.assertEqual(
            self.view()["issue"]["tasks"][0]["links"],
            [dict(url="https://github.com/org/repo/issues/23", category="issue", label="Spec #23")],
        )

    def test_parallel_launches_and_late_updates(self):
        self.cmd("plan", "B", "Settings")
        barrier = threading.Barrier(2, timeout=15)

        def launch(key, provider, other):
            def run(*args, **kwargs):
                return subprocess.run(
                    [sys.executable, "-m", "dailies", *args],
                    env=context,
                    capture_output=True,
                    text=True,
                    timeout=15,
                    **kwargs,
                )

            def spawn(argv, env):
                context.update(env)
                barrier.wait()
                self.assertEqual(run("note", key, "Update", check=True).returncode, 0)
                self.assertIn("active assistant session", run("note", other, "Wrong").stderr)
                for phase in ("before", "after"):
                    self.assertFalse(run("observe", provider, phase, input=body, check=True).stderr)
                return subprocess.Popen([sys.executable, "-c", "pass"])

            context = {}
            body = json.dumps(
                {"tool_use_id": "same", "tool_name": "Bash", "tool_input": {"command": "pytest"}}
            )
            store = Store(self.path)
            with closing(store.db):
                code = assistants.launch(store, key, provider, "Troy", None, None, None, [], spawn=spawn)
                self.assertEqual(code, 0)
                self.assertIn("skipped", run("observe", provider, "before", input=body).stderr)
                self.assertIn("active assistant session", run("note", key, "late").stderr)
                events = store.read(key).events
                name = assistants.PROVIDERS[provider].name
                self.assertEqual([e["origin"] for e in events if e["kind"] == "note"], [name + " · CLI"])
                self.assertEqual([e["origin"] for e in events if e.get("native")], [name + " · hook"] * 2)

        with (
            patch("dailies.assistants.shutil.which", return_value=sys.executable),
            ThreadPoolExecutor(2) as pool,
        ):
            launches = [pool.submit(launch, "A", "claude", "B"), pool.submit(launch, "B", "codex", "A")]
            for future in launches:
                future.result()
