"""Hook contract tests with isolated launch context. No network or real assistant profiles."""

import functools
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import tomllib
import unittest
from contextlib import chdir, closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

from dailies import (
    __version__,
    assistants,
    changelog,
    cli,
    dashboard,
    integrations,
    live_tools,
    observations,
    reports,
    web,
    web_activity,
)
from dailies.storage import Store
from dailies.tracker import IDLE, Error
from tools.checkpoint import pending_count


class NativeHooks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve()
        self.db = self.path / "shared.db"
        self.now = 100000
        self.store = Store(self.db, clock=lambda: self.now)
        self.addCleanup(self.store.db.close)
        self.store.write("UI-126", "plan", "Sam", title="Build", project="Portal")
        self.cache = web_activity.ActivityCache()
        env = patch.dict(
            os.environ,
            DAILIES_DB=str(self.db),
            DAILIES_USER="Sam",
            DAILIES_FEATURE="UI-126",
            DAILIES_PROJECT="Portal",
            DAILIES_AGENT="first",
            DAILIES_SESSION="kiro-1",
        )
        env.start()
        self.addCleanup(env.stop)

    def cmd(self, *args, code=0):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(args) or 0, code)
        return out.getvalue()

    def bundled_integrations(self, pending):
        root = Path(__file__).resolve().parents[1]
        package = tomllib.loads((root / "pyproject.toml").read_text())["project"]
        self.assertEqual(package["version"], __version__)
        self.assertEqual(changelog.RELEASES[0]["version"], __version__)
        skill = Path(assistants.__file__).with_name("SKILL.md").read_bytes()
        meta = yaml.safe_load(skill.decode().split("---", 2)[1])
        self.assertEqual(meta["metadata"]["version"], __version__)
        self.assertIn(f"# Track work with Dailies · {__version__}", skill.decode())
        plugin = integrations.config("opencode")
        self.assertEqual(plugin.splitlines()[0], f"// Dailies plugin {__version__}")
        if pending:
            return
        self.assertEqual(assistants.skill_version(skill), __version__)
        digest = hashlib.sha256(plugin.encode()).hexdigest()
        self.assertEqual(integrations.PLUGIN_VERSIONS[digest], __version__)

    def test_bundled_integrations_match_the_package(self):
        root = Path(__file__).resolve().parents[1]
        pending = pending_count(root) > 0
        self.bundled_integrations(pending)

    def test_bundled_digests_are_required_without_pending_fragments(self):
        skill = Path(assistants.__file__).with_name("SKILL.md").read_bytes()
        plugin = integrations.config("opencode").encode()
        known = {hashlib.sha256(plugin).hexdigest(): __version__}
        with (
            patch.dict(assistants.SKILL_VERSIONS, clear=True),
            patch.dict(integrations.PLUGIN_VERSIONS, known),
        ):
            with self.assertRaises(AssertionError):
                self.bundled_integrations(pending=False)
            self.bundled_integrations(pending=True)
            assistants.SKILL_VERSIONS[hashlib.sha256(skill).hexdigest()] = __version__
            self.bundled_integrations(pending=False)

    def test_plugin_version_and_safe_refresh(self):
        path = self.path / integrations.PROJECT["opencode"]
        path.parent.mkdir(parents=True)
        args = ["integrate", "opencode", "--path", str(self.path)]
        old = b"// Dailies plugin 0.5.1.dev0"
        path.write_bytes(old)
        self.assertIn("conflict", self.cmd(*args, "--install", code=1))
        self.assertEqual(path.read_bytes(), old)
        digest = hashlib.sha256(old).hexdigest()
        with patch.dict(integrations.PLUGIN_VERSIONS, {digest: "9.9.9"}):
            self.assertIn("conflict", self.cmd(*args, "--install", code=1))
            self.assertEqual(path.read_bytes(), old)
        with patch.dict(integrations.PLUGIN_VERSIONS, {digest: "0.5.1.dev0"}):
            self.assertIn("installed 0.5.1.dev0", self.cmd(*args, "--check", code=1))
            self.assertIn("upgraded", self.cmd(*args, "--install"))
        self.assertEqual(path.read_text(), integrations.config("opencode"))
        self.assertIn(f"installed {__version__} · bundled {__version__}", self.cmd(*args, "--check"))

    def test_config(self):
        def generate(*args, **kwargs):
            return self.cmd("integrate", "--path", str(self.path), *args, **kwargs)

        self.assertIn("Preview", generate())
        self.assertIn("missing", generate("--check", code=1))
        self.assertIn("execute.before", generate("opencode", "--print"))
        self.assertIn(
            "copilot failure",
            json.loads(generate("ghcp", "--print"))["hooks"]["postToolUseFailure"][0]["bash"],
        )
        with self.assertRaises(Error):
            generate("other")
        with self.assertRaises(Error):
            generate("--print")
        with patch.object(Path, "home", return_value=self.path):
            self.assertIn(".copilot/hooks", self.cmd("integrate", "ghcp", "--user"))
        claude = self.path / integrations.PROJECT["claude"]
        claude.parent.mkdir()
        claude.write_text("{}")
        self.assertIn("No files", generate("--install", code=1))
        self.assertFalse((self.path / ".kiro").exists())
        self.assertEqual(claude.read_text(), "{}")
        claude.unlink()
        self.assertEqual(generate("--install").count(" installed  "), 5)
        report = generate("--check")
        self.assertEqual(report.count("configured"), 5)
        self.assertIn("Client trust and hook execution are unverified", report)
        self.assertIn("/hooks", report)
        self.assertNotIn("open /hooks", generate("claude", "--check"))
        self.assertIn("PreToolUse", json.loads(generate("codex", "--print"))["hooks"])
        self.assertEqual(generate("--install").count("configured"), 5)
        kiro = self.path / integrations.PROJECT["kiro"]
        config = json.loads(kiro.read_text())
        self.assertEqual(config["version"], "v1")
        self.assertEqual([h["trigger"] for h in config["hooks"]], ["PreToolUse", "PostToolUse"])
        kiro.unlink()
        kiro.symlink_to(claude)
        self.assertIn("symlink", generate("kiro", "--install", code=1))

    def test_user_merge(self):
        with patch.object(Path, "home", return_value=self.path):

            def setup(*args, code=0):
                return self.cmd("integrate", "--user", *args, code=code)

            with self.assertRaises(Error):
                setup("--merge")
            dest = self.path / integrations.USER["claude"]
            dest.parent.mkdir()
            original = dict(
                model="custom",
                hooks={
                    "PreToolUse": [dict(hooks=[dict(type="command", command="custom")])],
                    "Stop": [dict(hooks=[])],
                },
            )
            raw = json.dumps(original).encode()
            dest.write_bytes(raw)
            dest.chmod(0o600)
            other = self.path / integrations.USER["codex"]
            other.parent.mkdir()
            other.write_text("{}")
            self.assertEqual(setup().count("mergeable"), 2)
            self.assertIn("--merge", setup("--install", code=1))
            self.assertIn("--merge", setup("--check", code=1))
            self.assertEqual(dest.read_bytes(), raw)
            self.assertFalse((self.path / ".kiro").exists())
            result = setup("--install", "--merge")
            self.assertEqual(result.count("merged"), 2)
            self.assertEqual(result.count(" installed  "), 3)
            merged = json.loads(dest.read_bytes())
            for event, groups in json.loads(integrations.config("claude"))["hooks"].items():
                self.assertEqual(merged["hooks"][event], original["hooks"].get(event, []) + groups)
            self.assertEqual(merged["model"], "custom")
            self.assertEqual(merged["hooks"]["Stop"], original["hooks"]["Stop"])
            self.assertEqual(setup("--check").count("configured"), 5)
            self.assertEqual(setup("--install", "--merge").count("configured"), 5)
            (backup,) = dest.parent.glob("*.bak")
            self.assertEqual(backup.read_bytes(), raw)
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
            dest.write_text("{}")
            with self.assertRaises(Error), redirect_stdout(io.StringIO()):
                integrations.merge_user_file(dest, raw, b"wrong")
            self.assertEqual(dest.read_text(), "{}")

    def test_user_merge_refuses_conflicts(self):
        with patch.object(Path, "home", return_value=self.path):
            dest = self.path / integrations.USER["codex"]
            dest.parent.mkdir()
            hooks = json.loads(integrations.config("codex"))["hooks"]
            hooks["PreToolUse"] *= 2
            for value in [
                "[]",
                "{",
                '{"hooks":null}',
                '{"hooks":{},"hooks":{}}',
                '{"disableAllHooks":true}',
                '{"hooks":{"PreToolUse":{}}}',
                '{"hooks":{"PreToolUse":[{}]}}',
                json.dumps(dict(hooks=hooks)),
                integrations.config("codex").replace("before", "old"),
            ]:
                dest.write_text(value)
                self.assertIn("No files", self.cmd("integrate", "--user", "--install", "--merge", code=1))
                self.assertEqual(dest.read_text(), value)
                self.assertFalse((self.path / ".claude").exists())

    def test_overlapping_calls_drain_before_retry(self):
        self.session()
        for phase, command in [
            ("before", "pytest"),
            ("before", "go build"),
            ("after", "go build"),
            ("before", "ls"),
            ("failure", "pytest"),
            ("after", "ls"),
            ("before", "pytest"),
            ("after", "pytest"),
        ]:
            self.now += 1
            self.send(phase, dict(tool_name="bash", tool_input=dict(command=command)))
        rows = self.view()["lanes"][0]["attempts"]
        self.assertEqual(
            [(a["name"], a["outcome"]) for a in rows], [("Tests", "stopped"), ("Tests", "finished")]
        )
        self.assertEqual(self.view()["toolElapsed"], 1)
        self.assertIn("timing unavailable", self.cmd("changelog", "UI-126"))

    def test_live_observation_survives_history_limit(self):
        self.session()
        test = dict(tool_name="bash", tool_input={"command": "pytest"}, tool_use_id="test")
        self.send("before", test)
        for i in range(12):
            build = dict(tool_name="bash", tool_input={"command": "go build"}, tool_use_id=str(i))
            self.now += 1
            self.send("before", build)
            self.now += 1
            self.send("after", build)
        self.now += 73
        data = self.view()
        self.assertEqual(data["toolElapsed"], 97)
        self.assertEqual(data["lanes"][0]["attempts"][-1]["outcome"], "running")
        self.assertEqual(data["attemptCount"], 12)
        snap = reports.snapshot(self.store.read("UI-126"), "activity", self.now, {})
        cache = {}
        self.store.refresh(cache)
        lines, *_ = dashboard.screen(
            reports.choose(cache, False, self.now), "UI-126", snap, "activity", self.now, 114, 30
        )
        text = " ".join(lines)
        self.assertIn("Tests  running", text)
        self.assertNotIn("dailies begin", text)
        self.send("after", test)
        self.assertEqual(self.view()["toolElapsed"], 97)

    def test_active_workflow_survives_lane_limit(self):
        for i in range(4):
            self.session("kiro-" + str(i), str(i))
            for phase in ("before", "after"):
                self.send(phase, dict(tool_name="fs_write"))
                self.now += 1
        self.store.write("UI-126", "begin", "Sam", user="Sam", lane="manual", name="review")
        self.now += 25
        data = self.view()
        self.assertEqual(data["lanes"][0]["lane"], "manual")
        self.assertEqual(data["effort"], 25)
        self.assertEqual(data["toolElapsed"], 4)

    def session(self, sid="kiro-1", actor="first", operation="start"):
        self.store.write("UI-126", "session", actor, user="Sam", session=sid, operation=operation)
        os.environ.update(DAILIES_SESSION=sid, DAILIES_AGENT=actor)

    def send(self, phase, body, provider=None, skip=False):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        with (
            patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw))),
            redirect_stderr(io.StringIO()) as err,
            patch("dailies.storage.time.time", return_value=self.now),
        ):
            self.assertEqual(
                self.cmd("observe", provider or os.environ["DAILIES_SESSION"].split("-")[0], phase), ""
            )
            self.assertEqual(bool(err.getvalue()), skip, err.getvalue())
            return err.getvalue()

    def test_callback_writer_contention(self):
        self.session()
        body = {"tool_use_id": "one", "tool_name": "Bash", "tool_input": {"command": "pytest"}}
        with closing(sqlite3.connect(self.db, check_same_thread=False)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            release = threading.Timer(0.4, writer.rollback)
            release.start()
            try:
                self.send("before", body)
            finally:
                release.join()
            self.send("before", body)
            events = self.store.read("UI-126").events
            self.assertEqual(sum(bool(e.get("native")) for e in events), 1)
            writer.execute("BEGIN IMMEDIATE")
            message = self.send("after", body, skip=True)
            self.assertIn("database is busy", message)
            self.assertNotIn("pytest", message)
            self.assertNotIn(str(self.db), message)
            writer.rollback()
        self.assertEqual(self.store.read("UI-126").events, events)
        self.session(operation="end")
        self.assertNotIn("database is busy", self.send("after", body, skip=True))
        self.assertEqual(len(self.store.read("UI-126").events), len(events) + 1)

    def test_regular_callback_contention(self):
        body = {"session_id": "trial", "tool_use_id": "one", "tool_name": "Bash"}
        with patch.dict(os.environ, DAILIES_SESSION=""), patch("dailies.live_tools.record") as record:
            record.side_effect = sqlite3.OperationalError("database is locked")
            self.assertIn("database is busy", self.send("before", body, provider="claude", skip=True))
            record.assert_called_once()
            record.side_effect = sqlite3.OperationalError("unrelated")
            self.assertNotIn("database is busy", self.send("before", body, provider="claude", skip=True))

    def view(self):
        with patch("dailies.storage.time.time", return_value=self.now):
            return web.view(self.db, "view=activity&hours=4", None, False, activity=self.cache)[2][
                "activity"
            ]

    def test_start_on_dedicated_branch(self):
        def git(*args):
            subprocess.run(["git", *args], capture_output=True, check=True)

        with (
            patch.dict(os.environ, DAILIES_SESSION="", DAILIES_FEATURE=""),
            chdir(self.path),
            patch("dailies.storage.time.time", return_value=self.now),
            patch("dailies.web.time.time", return_value=self.now),
        ):
            for key in ("UI-126", "UI-127"):
                if key == "UI-127":
                    self.cmd("plan", key, "Next", "--project", "Portal")
                self.cmd("add", key, "Check")
            args = ("--current-branch", "--json")

            def start(key="UI-126", task="1"):
                return json.loads(self.cmd("start", key, task, *args))

            original = self.store.read("UI-126").events
            with self.assertRaisesRegex(Error, "dedicated"):
                start()
            git("init", "--initial-branch=main")
            git("remote", "add", "origin", "https://github.com/sample/demo.git")
            git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
            with self.assertRaisesRegex(Error, "dedicated"):
                start()
            git("symbolic-ref", "HEAD", "refs/heads/demo/one")
            body = dict(tool_name="bash", session_id="same", tool_use_id="first", cwd=str(self.path))
            self.send("before", body, "claude")
            self.assertIsNone(self.view()["live"][0]["issue"])
            with self.assertRaises(Error):
                start(task="99")
            with patch.dict(os.environ, DAILIES_SESSION="kiro-bad", DAILIES_FEATURE="UI-126"):
                with self.assertRaisesRegex(Error, "session"):
                    start()
            self.assertEqual(self.store.read("UI-126").events, original)
            self.assertEqual(start()["kind"], "start")
            events = self.store.read("UI-126").events
            self.assertEqual([e["kind"] for e in events[-2:]], ["link", "start"])
            self.assertEqual(
                events[-2]["attachment"]["url"], "https://github.com/sample/demo/tree/demo/one"
            )
            self.assertEqual(self.view()["live"][0]["issue"], "UI-126")
            self.assertEqual(len(json.loads(self.cmd("activity", "UI-126", "--json"))["live"]), 1)
            with self.assertRaisesRegex(Error, "another issue"):
                start("UI-127")
            self.assertEqual(len(self.store.read("UI-127").events), 2)
            self.cmd("pause", "UI-126", "1")
            start()
            self.assertEqual(len(self.store.read("UI-126").events), len(events) + 2)
            git("symbolic-ref", "HEAD", "refs/heads/demo/two")
            with self.assertRaisesRegex(Error, "Already running"):
                start()
            start("UI-127")
            self.send("before", dict(body, tool_use_id="second"), "claude")
            self.assertEqual([r["issue"] for r in self.view()["live"]], ["UI-127", "UI-126"])

    def test_competing_branch_starts(self):
        from concurrent.futures import ThreadPoolExecutor

        self.store.write("UI-127", "plan", "Sam", title="Next")
        keys = ["UI-126", "UI-127"]
        for key in keys:
            self.store.write(key, "add", "Sam", name="Check")
        barrier = threading.Barrier(2)

        def claim(key):
            store = Store(self.db)
            with closing(store.db):
                barrier.wait(timeout=10)
                try:
                    store.write(
                        key,
                        "start",
                        "Sam",
                        id=1,
                        branch_candidates=["https://github.com/sample/demo/tree/claim"],
                    )
                except Error as error:
                    self.assertIn("another issue", str(error))
                    return 0
                return 1

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(claim, keys)), 1)
        self.assertEqual(sorted(len(self.store.read(k).events) for k in keys), [2, 4])

    def test_dedicated_branch_link(self):
        def git(*args):
            subprocess.run(["git", "-C", str(self.path), *args], capture_output=True, check=True)

        args = ("link", "UI-126", "--current-branch", "--json")
        git("init", "--initial-branch=demo/one")
        git("remote", "add", "origin", "git@github.com:sample/demo.git")
        self.store.write("UI-127", "plan", "Sam", title="Next", project="Portal")
        with (
            patch.dict(os.environ, DAILIES_SESSION="", DAILIES_FEATURE=""),
            chdir(self.path),
            patch("dailies.storage.time.time", return_value=self.now),
            patch("dailies.web.time.time", return_value=self.now),
        ):
            with self.assertRaisesRegex(Error, "dedicated"):
                self.cmd(*args)
            git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/release")
            with self.assertRaisesRegex(Error, "alone"):
                self.cmd(*args, "--task", "1")
            with self.assertRaisesRegex(Error, "Supply"):
                self.cmd("link", "UI-126")
            for provider in ("claude", "codex"):
                payload = dict(tool_name="bash", session_id="same", tool_use_id="same", cwd=str(self.path))
                self.send("before", payload, provider)
            self.assertEqual([r["issue"] for r in self.view()["live"]], [None, None])
            link = json.loads(self.cmd(*args))
            self.assertEqual(link["attachment"]["url"], "https://github.com/sample/demo/tree/demo/one")
            before = self.store.read("UI-126").events
            self.assertEqual(json.loads(self.cmd(*args))["result"], "already linked")
            self.assertEqual(self.store.read("UI-126").events, before)
            self.assertEqual([r["issue"] for r in self.view()["live"]], ["UI-126", "UI-126"])
            self.assertEqual(len(json.loads(self.cmd("activity", "UI-126", "--json"))["live"]), 2)
            with self.assertRaisesRegex(Error, "another issue"):
                self.cmd("link", "UI-127", "--current-branch")
            blob = (
                subprocess.check_output(["git", "hash-object", "-w", "--stdin"], input=b"tag")
                .decode()
                .strip()
            )
            git("update-ref", "refs/tags/release", blob)
            for branch in ("release", "main", "master"):
                git("symbolic-ref", "HEAD", "refs/heads/" + branch)
                with self.assertRaisesRegex(Error, "dedicated"):
                    self.cmd(*args)
            git("symbolic-ref", "HEAD", "refs/heads/demo/two")
            self.cmd("link", "UI-127", "--current-branch")
            self.assertEqual(len(self.store.read("UI-127").events), 2)
            self.assertEqual(self.store.read("UI-126").events, before)

    def test_common_branch_names(self):
        for host, route in (("github.com", "tree"), ("bitbucket.org", "branch")):
            for branch in (
                "main",
                "Master",
                "TRUNK",
                "develop",
                "development",
                "topic/main",
                "release",
                "main/feature",
            ):
                refs = json.dumps([f"https://{host}/org/demo/{route}/{branch}"])
                self.assertEqual(
                    live_tools._common_branch(refs),
                    branch in ("main", "Master", "TRUNK", "develop", "development"),
                )
        for repo in ("group/sub/demo", "group/sub/deeper/demo"):
            for branch, expected in (("main", True), ("feature/main", False), ("main/feature", False)):
                for route in ("tree", "branch"):
                    refs = json.dumps([f"https://gitlab.example/{repo}/{route}/{branch}"])
                    self.assertEqual(live_tools._common_branch(refs), expected, (repo, branch))
        for refs in ("[]", "[null]"):
            self.assertFalse(live_tools._common_branch(refs))

    @staticmethod
    def run_git(directory, *args):
        return subprocess.run(["git", "-C", str(directory), *args], check=True, capture_output=True)

    def test_nested_namespace_common_branch_is_generated_and_classified(self):
        for branch, expected in (("main", True), ("feature/main", False)):
            with self.subTest(branch=branch):
                directory = self.path / ("nested-" + branch.replace("/", "-"))
                directory.mkdir()
                git = functools.partial(self.run_git, directory)
                git("init", "-q")
                git("remote", "add", "origin", "ssh://git@gitlab.example/group/sub/demo.git")
                git("symbolic-ref", "HEAD", "refs/heads/" + branch)
                refs = live_tools.branch_refs(str(directory))
                self.assertTrue(refs)
                self.assertEqual(live_tools._common_branch(json.dumps(refs)), expected)

    def test_hook_attribution_reasons(self):
        first = "https://github.com/sample/demo/tree/hidden/main"
        shared = "https://github.com/sample/demo/tree/main"
        conflict = "https://github.com/sample/demo/tree/competing"
        self.store.write("UI-127", "plan", "Sam", title="Second", project="Portal")
        for key in ("UI-126", "UI-127"):
            self.store.write(key, "link", "Sam", refs=[conflict], category="branch")
        with (
            patch.dict(os.environ, DAILIES_SESSION="", DAILIES_FEATURE=""),
            patch("time.time", return_value=self.now),
        ):
            for i, refs in enumerate(([], [first], [first], [conflict], [shared])):
                payload = dict(toolName="Bash", sessionId="private", toolUseId=str(i))
                with patch.object(live_tools, "branch_refs", return_value=refs):
                    self.send("before", payload, "claude")
                    if i:
                        self.send("after", dict(payload, exit_code=1), "claude")

            def check(missing, unmatched, ambiguous, linked):
                raw = self.cmd("hook-status", "--json")
                report = json.loads(raw)
                self.assertEqual(
                    report["unlinked"], dict(noEvidence=missing, noMatch=unmatched, multiple=ambiguous)
                )
                self.assertEqual(
                    report["providers"][0], dict(name="Claude Code", calls=5, ended=4, linked=linked)
                )
                self.assertEqual(
                    report, web.view(self.db, "view=activity", None, False)[2]["activity"]["hookStatus"]
                )
                text = self.cmd("hook-status")
                self.assertEqual(report["noMatchBreakdown"], dict(commonBranch=1, other=unmatched - 1))
                self.assertIn("Common branch name · 1", text)
                self.assertIn("dailies run ISSUE", text)
                for marker in ("private", "github.com", "UI-126", "hidden", "competing"):
                    self.assertNotIn(marker, raw + text)
                self.assertIn("No branch or PR", text)
                self.assertIn("Multiple issues", text)
                self.assertEqual("No matching issue" in text, bool(unmatched - 1))

            check(1, 3, 1, 0)
            self.store.write("UI-126", "link", "Sam", refs=[first], category="branch")
            check(1, 1, 1, 2)

    def test_hook_status_sample(self):
        missing = self.path / "missing.db"
        with patch.dict(os.environ, DAILIES_DB=str(missing)), self.assertRaises(Error):
            self.cmd("hook-status")
        self.assertFalse(missing.exists())
        empty = json.loads(self.cmd("hook-status", "--json"))
        self.assertEqual(len(empty["providers"]), 5)
        self.assertFalse(any(row["calls"] for row in empty["providers"]))
        self.assertIn("Review Codex", self.cmd("hook-status"))
        with (
            patch.dict(os.environ, DAILIES_SESSION="", DAILIES_FEATURE=""),
            patch("time.time", return_value=self.now),
        ):
            for i in range(101):
                payload = dict(toolName="Bash", sessionId="private", toolUseId=str(i))
                self.send("before", payload, "claude")
                if i:
                    self.send("after", dict(payload, exit_code=0), "claude")
            report = json.loads(self.cmd("hook-status", "--hours", "4", "--json"))
            self.assertEqual(report["hours"], 4)
            self.assertEqual(
                report["providers"][0], dict(name="Claude Code", calls=100, ended=99, linked=0)
            )
            self.assertEqual(
                report, web.view(self.db, "view=activity&hours=4", None, False)[2]["activity"]["hookStatus"]
            )
            for query in ("project=Portal", "q=Claude"):
                self.assertNotIn(
                    "hookStatus", web.view(self.db, "view=activity&" + query, None, False)[2]["activity"]
                )
        with patch("time.time", return_value=self.now + 3601):
            self.assertEqual(json.loads(self.cmd("hook-status", "--json")), empty)

    def test_automatic_activity_tracks_checkout_then_resolves_existing_branch_link(self):
        def git(*args):
            subprocess.run(["git", "-C", str(self.path), *args], capture_output=True, check=True)

        git("init", "--initial-branch=demo/one")
        git("remote", "add", "origin", "git@github.com:sample/demo.git")
        self.store.write("UI-127", "plan", "Sam", title="Next", project="Portal")
        self.store.write(
            "UI-127",
            "link",
            "Sam",
            refs=["https://github.com/sample/demo/tree/demo/two"],
            category="branch",
        )
        payload = dict(
            toolName="Bash", sessionId="opaque", cwd=str(self.path), toolArgs='{"command":"pytest"}'
        )
        link = "https://github.com/sample/demo/tree/demo/one"
        with (
            patch.dict(os.environ, DAILIES_SESSION="", DAILIES_FEATURE=""),
            patch("dailies.web.time.time", return_value=self.now),
        ):
            self.send("before", dict(payload, toolUseId="alpha"), "claude")
            response = web.view(self.db, "view=activity", None, False)
            self.assertEqual(response[2]["activity"]["hookStatus"]["providers"][0]["linked"], 0)
            row = response[2]["activity"]["live"][0]
            self.assertEqual((row["issue"], row["outcome"], row["name"]), (None, "running", "Tests"))
            self.send("before", dict(payload, toolUseId="gamma"), "claude")
            git("symbolic-ref", "HEAD", "refs/heads/demo/two")
            self.send("before", dict(payload, toolUseId="beta"), "claude")
            self.send("after", dict(payload, toolUseId="alpha", exit_code=1), "claude")
            self.send("after", dict(payload, toolUseId="alpha", exit_code=0), "claude")
            self.store.write("UI-126", "link", "Sam", refs=[link], category="branch")
            status, tag, data = web.view(self.db, "view=activity", response[1], False)
            self.assertEqual(
                data["activity"]["hookStatus"]["providers"][0],
                dict(name="Claude Code", calls=3, ended=1, linked=3),
            )
            self.assertEqual(status, 200)
            self.assertEqual(
                [(r["issue"], r["outcome"]) for r in data["activity"]["live"]],
                [("UI-126", "failed"), ("UI-127", "running"), ("UI-126", "running")],
            )
            self.assertEqual(web.view(self.db, "view=activity", tag, False)[0], 304)
            selection = web.view(self.db, "key=UI-127", None, False)[2]["issue"]
            self.assertEqual(len(selection["live"]), 1)
            self.assertEqual(selection["live"][0]["issue"], "UI-127")
            self.store.write("UI-127", "link", "Sam", refs=[link], category="branch")
            self.assertIsNone(
                web.view(self.db, "view=activity", None, False)[2]["activity"]["live"][0]["issue"]
            )

    def test_interleaved_tools_across_branch_switch_and_pause(self):
        first, second = ("https://github.com/demo/app/tree/" + item for item in ("one", "two"))
        self.store.write("UI-127", "plan", "Sam", title="Second", project="Dispatch")
        for key, branch in (("UI-126", first), ("UI-127", second)):
            self.store.write(key, "link", "Sam", refs=[branch], category="branch")
            self.store.write(key, "add", "Sam", name="Run tests", test=True)
        baseline = self.store.latest_sequence()
        payload = dict(
            tool_name="bash", session_id="same", tool_use_id="one", tool_input={"command": "pytest"}
        )
        with (
            patch.dict(os.environ, DAILIES_SESSION="", DAILIES_FEATURE=""),
            patch.object(live_tools, "branch_refs", return_value=[first]) as refs,
            patch("dailies.storage.time.time", side_effect=lambda: self.now),
        ):
            self.send("before", payload, "claude")
            self.now += 1
            refs.return_value = [second]
            self.send("before", payload, "claude")
            self.send("before", payload, "codex")
            self.now += 2
            self.send("after", payload, "codex")
            self.send("after", payload, "codex")
            self.assertEqual(self.store.latest_sequence(), baseline)
            self.store.write("UI-126", "suspend", "Sam")
            self.now += 1
            refs.return_value = [first]
            paused = dict(payload, tool_use_id="paused")
            self.send("before", paused, "claude")
            self.now += 1
            self.store.write("UI-126", "resume", "Sam")
            self.send("after", paused, "claude")
            self.send("after", payload, "claude")
            for key, provider, durations in (
                ("UI-126", "Claude Code", [None, None]),
                ("UI-127", "Codex", [2]),
            ):
                data = json.loads(self.cmd("activity", key, "--json"))
                rows = data["live"]
                self.assertEqual([row["seconds"] for row in rows], durations)
                self.assertEqual({row["provider"] for row in rows}, {provider})
                self.assertEqual(rows, web.view(self.db, "key=" + key, None, False)[2]["issue"]["live"])
                self.assertIn(provider, self.cmd("activity", key))
                self.assertEqual(data["done"], 0)
                self.assertEqual(data["times"]["active"], 0)
            self.assertIn("timing unavailable", self.cmd("activity", "UI-126"))
            self.assertNotIn("toolElapsed", self.view())
            self.assertEqual(self.view()["effort"], 0)
            self.store.write("UI-127", "link", "Sam", refs=[first], category="branch")
            self.send("before", dict(payload, tool_use_id="ambiguous"), "codex")
            self.assertIsNone(self.view()["live"][0]["issue"])
            scoped = live_tools.recent(self.store.db, self.now, 0, "Dispatch", "")
            self.assertEqual([item["issue"] for item in scoped], ["UI-127"])
            self.assertEqual(self.store.latest_sequence(), baseline + 3)

    def test_unfinished_burst_prefers_latest_starts_then_revision(self):
        db = self.store.db
        live_tools.ensure_tables(db)
        with db:
            db.executemany(
                """INSERT INTO live_tools VALUES
                (?,?,?,'Codex','Shell',?,NULL,'running','[]',NULL)""",
                [(str(i), i, str(i), self.now - (50 if i == 102 else 1)) for i in range(1, 103)],
            )
        rows = live_tools.recent(db, self.now, 0, "", "")
        self.assertEqual([r["scope"] for r in rows], [str(i) for i in range(101, 1, -1)])

    def test_active_call_survives_a_different_sessions_burst(self):
        db = self.store.db
        live_tools.ensure_tables(db)
        now = self.now
        with db:
            db.execute(
                """INSERT INTO live_tools VALUES
                ('first',1,'aaaaaaaa','Codex','Shell',?,NULL,'running','[]','UI-126')""",
                (now - 120,),
            )
            db.executemany(
                """INSERT INTO live_tools VALUES
                (?,?, 'bbbbbbbb','Claude Code','Shell',?,?,'finished','[]',NULL)""",
                [(str(i), i + 2, now - 110 + i, now - 109.9 + i) for i in range(100)],
            )

        def check():
            rows = self.view()["live"]
            self.assertEqual(len(rows), 100)
            self.assertEqual(rows[-1]["outcome"], "running")
            self.assertEqual([r["started"] for r in rows[:-1]], list(range(now - 11, now - 110, -1)))
            self.assertEqual(live_tools.recent(db, now, 0, "Portal", ""), rows[-1:])
            self.assertEqual(live_tools.recent(db, now, 0, "Other", ""), [])
            self.assertEqual(live_tools.recent(db, now, 0, "", "codex"), rows[-1:])
            self.assertEqual(live_tools.recent(db, now, now - 119, "", "codex"), [])
            self.assertEqual(
                live_tools.recent(db, now + IDLE - 120, 0, "", "codex")[0]["outcome"], "running"
            )
            self.assertEqual(live_tools.recent(db, now + IDLE - 119, 0, "", "codex"), [])
            with patch("dailies.storage.time.time", return_value=now):
                self.assertEqual(json.loads(self.cmd("activity", "UI-126", "--json"))["live"], rows[-1:])

        check()
        db.execute("DROP INDEX live_tool_unfinished")
        check()
        with db:
            db.execute(
                "UPDATE live_tools SET revision=102, finished=?, outcome='finished' WHERE key='first'",
                (now,),
            )
        self.assertEqual([r["outcome"] for r in self.view()["live"]], ["finished"] * 100)
        self.assertEqual(self.store.latest_sequence(), 1)

    def test_timestamped_retries_never_drain_a_new_anonymous_call(self):
        with (
            patch.dict(os.environ, DAILIES_SESSION="", DAILIES_FEATURE=""),
            patch.object(live_tools, "RETRY_WINDOW", 3),
        ):

            def callback(phase, stamp):
                self.send(phase, dict(tool_name="bash", session_id="native", timestamp=stamp), "kiro")
                self.now += 1

            for phase, stamp in [
                ("before", 1),
                ("before", 1),
                ("after", 2),
                ("before", 3),
                ("after", 2),
                ("after", 4),
            ]:
                callback(phase, stamp)
            rows = live_tools.recent(self.store.db, self.now, 0, "", "")
            self.assertEqual([row["seconds"] for row in rows], [2, 2])
            self.assertEqual(
                self.store.db.execute("SELECT count(*) FROM live_tool_receipts").fetchone()[0], 3
            )
            callback("before", 5)
            self.assertIsNone(live_tools.recent(self.store.db, self.now - 20, 0, "", "")[0]["seconds"])

    def test_automatic_anonymous_callbacks_drain_overlapping_calls(self):
        payload = dict(
            tool_name="bash",
            session_id="provider-session",
            tool_input={"command": "pytest private-marker"},
            prompt="private-marker",
            tool_response={"stdout": "private-marker"},
        )
        with patch.dict(os.environ, DAILIES_SESSION="", DAILIES_FEATURE=""):
            for phase in (
                "after",
                "before",
                "before",
                "before",
                "after",
                "after",
                "after",
                "before",
                "after",
            ):
                self.send(phase, payload, "kiro")
                self.now += 1
            self.assertEqual(live_tools.recent(self.store.db, self.now, 0, "Portal", "unlinked"), [])
            rows = live_tools.recent(self.store.db, self.now, 0, "", "unlinked")
            self.assertEqual(rows, live_tools.recent(self.store.db, self.now, 0, "", "no issue linked"))
            self.assertEqual([row["outcome"] for row in rows], ["finished", "uncertain"])
            self.send("before", dict(payload, tool_name="apply_patch"), "codex")
            newest = live_tools.recent(self.store.db, self.now + IDLE + 1, 0, "", "codex")[0]
            self.assertEqual(newest["outcome"], "stale")
            raw = self.store.db.execute("SELECT * FROM live_tools").fetchall()
            self.assertNotIn("provider-session", repr(raw))
            self.assertNotIn("private-marker", repr(raw))
            self.assertNotIn("private-marker", repr(rows))

    def test_automatic_callbacks_need_a_session_and_existing_tracker(self):
        payload = dict(tool_name="bash", cwd=".")
        with patch.dict(os.environ, DAILIES_SESSION="", DAILIES_FEATURE=""):
            self.send("before", payload, "copilot")
            self.assertIsNone(live_tools.revision(self.store.db))
            payload["sessionId"] = "copilot-session"
            missing = self.path / "uninitialized.db"
            with patch.dict(os.environ, DAILIES_DB=str(missing)):
                self.send("before", payload, "copilot")
                self.assertFalse(missing.exists())
            with patch.object(live_tools, "branch_refs", return_value=[]) as refs:
                self.send("before", payload, "copilot")
                refs.assert_called_once_with(os.getcwd())
            self.assertIsNotNone(live_tools.revision(self.store.db))

    def test_automatic_pr_verification_and_link(self):
        self.store.write("UI-126", "pr", "Sam", ref="sample/demo#13", status="open")
        origin = "https://github.com/sample/demo/tree/change/one"
        payload = dict(
            tool_name="bash", session_id="native", tool_use_id="pr", tool_input={"command": "gh pr merge"}
        )
        with (
            patch.dict(os.environ, DAILIES_SESSION="", DAILIES_FEATURE=""),
            patch.object(live_tools, "branch_refs", return_value=[origin]),
            patch.object(live_tools.subprocess, "Popen") as spawn,
        ):
            self.send("before", payload, "claude")
            self.send("after", payload, "claude")
            self.send("after", payload, "claude")
            spawn.assert_called_once()
            path, attempt = spawn.call_args.args[0][-2:]
            self.assertEqual(path, str(self.db))
        pull = dict(
            number=13,
            state="closed",
            merged_at="now",
            draft=False,
            head_repo="sample/demo",
            base_repo="sample/demo",
            head_branch="change/one",
        )
        with patch.object(live_tools.github_evidence, "get", return_value={"matches": [pull]}) as get:
            live_tools.worker(self.db, attempt)
            live_tools.worker(self.db, "unknown")
            get.assert_called_once()
            self.assertIn("head=sample%3Achange%2Fone", get.call_args.args[0])
            activity = live_tools.recent(self.store.db, self.now, 0, "Portal", "")[0]
            self.assertEqual(activity["issue"], "UI-126")
            self.assertEqual(activity["pull"]["state"], "merged")
            self.assertEqual(live_tools.recent(self.store.db, self.now, 0, "Other", ""), [])
            get.return_value = None
            live_tools.verify_pr(self.store.db, attempt)
            api = live_tools.pull_on_branch
            for state, draft, merged_at, expected in [
                ("open", True, None, "draft"),
                ("open", False, None, "open"),
                ("closed", False, None, "closed"),
                ("unknown", False, None, None),
            ]:
                get.return_value = {"matches": [dict(pull, state=state, draft=draft, merged_at=merged_at)]}
                result = api("sample/demo", "change/one")
                self.assertEqual(result[1] if result else None, expected)
            for remote in [
                None,
                {"matches": [pull, pull]},
                {"matches": [dict(pull, number="13")]},
                {"matches": [dict(pull, head_repo="another/demo")]},
                {"matches": [dict(pull, base_repo="another/demo")]},
                {"matches": [dict(pull, head_branch="other")]},
            ]:
                get.return_value = remote
                self.assertIsNone(api("sample/demo", "change/one"))
        live_tools.worker(self.path / "absent.db", attempt)
        with (
            patch.dict(os.environ, DAILIES_SESSION="", DAILIES_FEATURE=""),
            patch.object(
                live_tools, "branch_refs", return_value=["https://git.local/sample/demo/tree/change"]
            ),
            patch.object(live_tools, "schedule_pr") as schedule,
        ):
            other = dict(payload, tool_use_id="non-github")
            self.send("before", other, "claude")
            self.send("after", other, "claude")
            schedule.assert_not_called()

    def test_checkout_detection_handles_unavailable_and_non_github_origins(self):
        self.assertEqual(live_tools.branch_refs("."), [])
        self.assertEqual(live_tools.branch_refs(self.path.as_posix()), [])
        for origin, ref in (
            ("https://git.local:8443/group/repo.git", "https://git.local:8443/group/repo/-/tree/demo/one"),
            ("ssh://git@bitbucket.org/group/repo.git", "https://bitbucket.org/group/repo/branch/demo/one"),
            ("https://github.com/group/repo.git", "https://github.com/group/repo/tree/demo/one"),
        ):
            with patch.object(live_tools, "git", side_effect=["refs/heads/demo/one", origin]):
                self.assertIn(ref, live_tools.branch_refs(self.path.as_posix()))
        with patch.object(
            live_tools, "git", side_effect=["refs/heads/demo", "https://example.com/test/../repo"]
        ):
            self.assertEqual(live_tools.branch_refs(self.path.as_posix()), [])
        with patch.object(live_tools, "git", side_effect=OSError):
            self.assertEqual(live_tools.branch_refs(self.path.as_posix()), [])
        broken = unittest.mock.Mock()
        broken.execute.side_effect = sqlite3.OperationalError("busy")
        with self.assertRaises(sqlite3.OperationalError):
            live_tools.revision(broken)

    def test_upgrade_exact_old_hooks_and_preserve_other_settings(self):
        with patch.object(Path, "home", return_value=self.path):
            for name in ("claude", "codex", "kiro", "copilot"):
                destination = self.path / integrations.USER[name]
                destination.parent.mkdir(parents=True, exist_ok=True)
                previous = integrations.config(name, legacy=True)
                if name == "claude":
                    data = json.loads(previous)
                    data["model"] = "custom"
                    previous = json.dumps(data)
                destination.write_text(previous)
            custom = self.path / integrations.USER["opencode"]
            custom.parent.mkdir(parents=True)
            custom.write_text("custom OpenCode plugin")
            self.assertIn("conflict", self.cmd("integrate", "opencode", "--user", "--check", code=1))
            initial = self.cmd(
                "integrate", "claude", "codex", "kiro", "copilot", "--user", "--check", code=1
            )
            self.assertEqual(initial.count("upgradeable"), 3)
            self.assertIn("mergeable", initial)
            result = self.cmd(
                "integrate", "claude", "codex", "kiro", "copilot", "--user", "--install", "--merge"
            )
            self.assertEqual(result.count("upgraded"), 3)
            self.assertIn("merged", result)
            active = json.loads((self.path / ".claude/settings.json").read_text())
            self.assertEqual(active["model"], "custom")
            self.assertNotIn("DAILIES_SESSION", json.dumps(active))

    def test_finish_without_a_start_is_ignored(self):
        self.session()
        before = self.store.latest_sequence()
        self.send("after", dict(tool_name="Bash", tool_use_id="lost", tool_input={"command": "pytest"}))
        self.assertEqual(self.store.latest_sequence(), before)

    def test_status_does_not_initialize_or_migrate(self):
        path = self.path / "missing.db"
        with patch.dict(os.environ, DAILIES_DB=str(path)):
            self.assertEqual(json.loads(self.cmd("list", "--json")), [])
            self.assertEqual(self.cmd("events"), "")
            with self.assertRaisesRegex(Error, "Create a plan"):
                self.cmd("events", "--follow")
            self.assertFalse(path.exists())
            path.touch()
            with self.assertRaisesRegex(ValueError, "Database version differs"):
                self.cmd("show", "UI-126", "--json")
            self.assertEqual(path.stat().st_size, 0)

    def test_bound_demo_is_isolated(self):
        self.session()
        seq = self.store.latest_sequence()
        self.assertIn("GH-52", self.cmd("changelog", "GH-52", "--demo"))
        self.assertIn("Portal", self.cmd("milestones", "show", "Portal", "--demo"))
        self.assertTrue(self.cmd("demo", "--once"))
        self.assertEqual(self.store.latest_sequence(), seq)

    def test_anonymous_start_during_pause(self):
        self.session()
        test = dict(tool_name="execute_bash", tool_input={"command": "pytest"}, timestamp="a")
        build = dict(tool_name="execute_bash", tool_input={"command": "go build"})
        self.store.write("UI-126", "suspend", "Sam")
        self.send("before", test)
        self.send("before", test)  # Duplicate notification.
        self.store.write("UI-126", "resume", "Sam")
        self.send("before", build)
        self.now += 1
        self.send("failure", test)
        self.now += 18
        self.send("after", build)
        self.send("before", build)
        self.now += 5
        self.send("after", build)
        rows = json.loads(self.cmd("activity", "UI-126", "--json"))["observations"]
        self.assertEqual(
            [(r["name"], r["outcome"], r["seconds"]) for r in rows], [("Build", "finished", 5)]
        )

    def test_late_completion_across_pause(self):
        self.session()
        start = dict(tool_name="execute_bash", tool_input={"command": "pytest"})
        build = dict(tool_name="execute_bash", tool_input={"command": "go build"})
        for during_pause in (False, True):
            self.send("before", start)
            self.store.write("UI-126", "suspend", "Sam")
            if during_pause:
                self.send("after", start)
            self.store.write("UI-126", "resume", "Sam")
            self.send("before", build)
            self.now += 1
            if not during_pause:
                self.send("after", start)
            self.now += 2
            self.send("after", build)
        rows = json.loads(self.cmd("activity", "UI-126", "--json"))["observations"]
        self.assertEqual([r["outcome"] for r in rows], ["stopped", "stopped", "finished"])
        self.assertEqual((rows[-1]["name"], rows[-1]["seconds"]), ("Build", 3))

    def test_copilot_exit_hint_in_session(self):
        self.session("copilot-test")
        trailer = "<shellId: 1 completed with exit code 1>"

        def body(text, **fields):
            return dict(resultType="success", textResultForLlm=text, **fields)

        cases = [
            (body("private-test-output\n" + trailer), "failed"),
            (body(trailer.replace("code 1", "code 0")), "finished"),
            (body("x" * 4096 + "\r\n" + trailer.replace("code 1", "code 127")), "failed"),
            (body(trailer + "\n<shellId: 2 completed with exit code 0>"), "finished"),
            (body("prefix" + trailer), "finished"),
            (body("x" * 128 + trailer), "finished"),
            (body(trailer + "more"), "finished"),
            (body(trailer.replace("code 1", "code 99999999999999")), "finished"),
            (body(trailer, exitCode=0), "finished"),
            (body(trailer, exit_code=None, exitCode=0), "finished"),
            (body(trailer.replace("code 1", "code 255")), "failed"),
            (body(trailer.replace("code 1", "code 256")), "finished"),
            (body(None), "finished"),
            (body("unknown", exit_code=2), "failed"),
            (dict(resultType="error", textResultForLlm=""), "failed"),
        ]
        for i, (result, expected) in enumerate(cases):
            with self.subTest(i=i):
                payload = dict(
                    toolName="bash", toolArgs=dict(command="private-test-command"), toolCallId=str(i)
                )
                self.send("before", payload)
                self.now += 1
                self.send("after", dict(payload, toolResult=result))
                self.send("after", dict(payload, toolResult=result))
                row = self.view()["lanes"][0]["attempts"][-1]
                self.assertEqual(row["outcome"], expected)
        events = self.store.read("UI-126").events
        self.assertEqual(sum(bool(e.get("native")) for e in events), 2 * len(cases))
        self.assertNotIn("private-test", json.dumps(events))
        self.assertNotIn("shellId", json.dumps(events))

    def test_copilot_exit_hint_is_scoped(self):
        with (
            patch.dict(os.environ, DAILIES_SESSION="", DAILIES_FEATURE=""),
            patch("dailies.web.time.time", return_value=self.now),
            patch("dailies.storage.time.time", return_value=self.now),
        ):
            self.cmd("link", "UI-126", "https://github.com/sample/demo/tree/demo", "--kind", "branch")
            with patch(
                "dailies.live_tools.branch_refs", return_value=["https://github.com/sample/demo/tree/demo"]
            ):
                for i, (provider, tool) in enumerate(
                    [("copilot", "bash"), ("copilot", "edit"), ("claude", "bash")]
                ):
                    entry = dict(
                        toolName=tool,
                        sessionId="local",
                        toolCallId=str(i),
                        toolArgs=dict(command="printf test"),
                    )
                    self.send("before", entry, provider)
                    self.now += 1
                    self.send(
                        "after",
                        dict(
                            entry,
                            toolResult=dict(
                                resultType="success",
                                textResultForLlm="\n<shellId: 2 completed with exit code 1>",
                            ),
                        ),
                        provider,
                    )
            rows = json.loads(self.cmd("activity", "UI-126", "--json"))["live"]
            self.assertEqual([r["outcome"] for r in rows], ["finished", "finished", "failed"])
            self.assertEqual(rows, self.view()["live"])
            self.assertNotIn("shellId", json.dumps(rows))

    def test_codex_exec_command_input(self):
        def observe(provider="codex", tool="exec_command", **args):
            data = dict(tool_name=tool, tool_input=args)
            return observations.normalize("session", "before", data, provider=provider)

        self.assertEqual(observe(cmd="pytest private-marker")["name"], "Tests")
        self.assertNotIn("private-marker", json.dumps(observe(cmd="pytest private-marker")))
        self.assertEqual(observe()["name"], "Shell")
        self.assertEqual(observe(cmd="gh pr create")["name"], "Pull request")
        self.assertEqual(observe(cmd="go build")["name"], "Build")
        self.assertIsNone(observe(cmd="dailies show UI-126"))
        self.assertEqual(observe(command="pytest", cmd="go build")["name"], "Tests")
        self.assertEqual(observe(provider="claude", cmd="pytest")["name"], "Shell")
        self.assertEqual(observe(tool="Bash", cmd="pytest")["name"], "Shell")

    def test_lifecycle(self):
        for provider, tool in [
            ("codex", "Bash"),
            ("claude", "Bash"),
            ("opencode", "bash"),
            ("kiro", "execute_bash"),
            ("copilot", "bash"),
        ]:
            sid = provider + "-launch"
            self.session(sid)
            body = dict(
                tool_name=tool,
                tool_use_id="secret-ID",
                session_id="secret-session",
                tool_input=dict(command="uv run pytest secret-path"),
                prompt="secret-prompt",
                tool_response=dict(exit_code=1, stdout="secret-log"),
            )
            if provider == "copilot":
                body = dict(
                    toolName=tool,
                    toolArgs=json.dumps({"command": "pytest secret"}),
                    timestamp=111,
                    sessionId="secret-session",
                    toolResult=dict(resultType="failure"),
                )
            self.send("before", body)
            self.send("before", body)
            self.now += 3
            self.assertEqual(self.view()["lanes"][0]["attempts"][-1]["outcome"], "running")
            for offset, active in ((0, True), (IDLE + 1, False)):
                data = web.view(self.db, "", None, True, sample_time=self.now + offset)[2]
                self.assertEqual(data["rows"][0]["running"], active)
            self.send("failure" if provider == "claude" else "after", body)
            self.send("after", body)
            self.now += 1
            retry = dict(body, tool_response="secret", tool_use_id="retry-secret", timestamp=333)
            if provider == "copilot":
                retry = dict(body, toolResult=dict(resultType="success"), timestamp=333)
            self.send("before", retry)
            self.now += 6
            self.send("after", retry)
            self.session(sid, operation="end")
            data = self.view()
            self.assertEqual(data["toolElapsed"], 9 * (data["attemptCount"] // 2))
            self.assertEqual(data["effort"], 0)
            self.assertEqual(data["activeElapsed"], 0)
            attempts = data["lanes"][0]["attempts"][-2:]
            self.assertEqual(
                [(a["outcome"], a["seconds"], a["name"]) for a in attempts],
                [("failed", 3, "Tests"), ("finished", 6, "Tests")],
            )
        self.assertEqual(data["attemptCount"], 10)
        self.assertNotIn("secret", self.cmd("timeline", "UI-126", "--json"))
        self.assertIn("Tests · finished", self.cmd("changelog", "UI-126"))
        self.assertIn("ASSISTANT TOOLS", self.cmd("activity", "UI-126"))
        report = json.loads(self.cmd("activity", "UI-126", "--json"))
        self.assertEqual(len(report["observations"]), 10)
        self.assertEqual(report["flows"], [])
        self.assertEqual(self.store.read("UI-126").counts(), (0, 0))

    def test_parallel_missing_and_overlapping(self):
        self.session()
        a = dict(tool_name="execute_bash", tool_input={"command": "make build"})
        self.send("before", a)
        self.session("kiro-2", "other")
        self.send("before", a)
        self.session("kiro-2", "other", "end")
        self.now += 1
        self.assertEqual(
            [lane["attempts"][0]["outcome"] for lane in self.view()["lanes"]], ["running", "stopped"]
        )
        os.environ.update(DAILIES_SESSION="kiro-1", DAILIES_AGENT="first")
        self.send("after", a)
        self.send("before", a)
        self.send("before", a)
        self.send("after", a)
        self.send("before", dict(tool_name="fs_write"))
        self.now += IDLE + 1
        self.assertEqual(self.view()["lanes"][0]["attempts"][-1]["outcome"], "stale")
        self.store.write("UI-126", "suspend", "Sam")
        self.send("before", dict(a, tool_use_id="unique"), skip=True)
        self.assertIn("unknown", self.cmd("activity", "UI-126"))
        self.now += 15000
        self.store.write("UI-126", "resume", "Sam")
        self.send("before", dict(tool_name="task"))
        self.assertEqual(self.view()["attemptCount"], 1)

    def test_drops(self):
        body = dict(tool_name="bash", tool_input=dict(command="ls"))
        self.send("before", body, provider="codex")
        self.send("before", body, skip=True)
        self.session()
        self.send("before", dict(tool_name="read"))
        self.send(
            "before", dict(tool_name="bash", tool_input=dict(command="dailies time UI-126 unit -- pytest"))
        )
        seq = self.store.latest_sequence()
        for raw in [b"!", b"[]", b" " * (observations.LIMIT + 1)]:
            self.send("before", raw, skip=True)
        missing = self.path / "new.db"
        old = self.path / "old.db"
        sqlite3.connect(old).close()
        for changes in [dict(DAILIES_DB=str(p)) for p in ("relative.db", old, missing)] + [
            dict(DAILIES_USER="Lee"),
            dict(DAILIES_PROJECT="Other"),
            dict(DAILIES_FEATURE="FOO"),
        ]:
            with patch.dict(os.environ, changes):
                self.send("before", body, skip=True)
        self.assertFalse(missing.exists())
        self.assertEqual(old.stat().st_size, 0)
        self.assertEqual(self.store.latest_sequence(), seq)
        self.session(operation="end")
        self.send("before", body, skip=True)
