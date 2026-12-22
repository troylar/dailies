"""Exercise the real CLI and local stand-ins without contacting assistant services."""

import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from dailies import assistants, changelog, cli
from dailies.storage import Store
from dailies.tracker import Error


class AssistantTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.root / "local.db"
        env = patch.dict(
            os.environ,
            DAILIES_DB=str(self.db),
            DAILIES_USER="Sam",
            DAILIES_CONFIG="",
            DAILIES_TEAM="",
            DAILIES_AGENT="",
            NO_COLOR="1",
            PATH=str(self.root),
        )
        env.start()
        self.addCleanup(env.stop)

    def cmd(self, *args, code=0, tty=False):
        out = io.StringIO()
        self.err = io.StringIO()
        with (
            redirect_stdout(out),
            redirect_stderr(self.err),
            patch.object(out, "isatty", return_value=tty),
            patch.object(sys.stdin, "isatty", return_value=tty),
        ):
            self.assertEqual(cli.main(args) or 0, code)
        return out.getvalue()

    def init(self, *args, **kwargs):
        return self.cmd("init", "--path", str(self.root), *args, **kwargs)

    def test_install(self):
        self.assertIn("preview", self.init())
        self.assertIn("missing", self.init("--check", code=1))
        self.assertIn("preview", self.init("ghcp", "copilot", "--dry-run"))
        self.assertEqual(list(self.root.iterdir()), [])
        data = json.loads(self.init("--all", "--json"))
        self.assertEqual([r["status"] for r in data["assistants"]], ["installed"] * 5)
        paths = list(self.root.rglob("SKILL.md"))
        self.assertEqual(len(paths), 3)
        before = [p.stat().st_ino for p in paths]
        self.assertIn("ready", self.init("--all"))
        self.assertIn("ready", self.init("--check"))
        self.assertEqual(before, [p.stat().st_ino for p in paths])
        for p in paths:
            # A checkpoint copies the root SKILL.md into the package. Until then the two can differ.
            self.assertEqual(p.read_bytes(), Path(assistants.__file__).with_name("SKILL.md").read_bytes())
        self.assertFalse(self.db.exists())
        for args in [("nope",), ("--all", "codex"), ("--path", str(self.db))]:
            with self.assertRaises(Error):
                self.init(*args)

    def test_conflicts(self):
        native = self.root / ".kiro"
        native.symlink_to(self.root)
        self.assertIn("symlink", self.init("--all", code=1))
        native.unlink()
        native.write_text("custom")
        self.assertIn("conflict", self.init("--all", code=1))
        self.assertEqual(list(self.root.iterdir()), [native])
        native.unlink()
        self.init("kiro")
        skill = self.root / assistants.PROVIDERS["kiro"].skill
        skill.write_text("mine")
        with patch("builtins.input", side_effect=["a", ""]):
            self.assertIn("No changes", self.init(tty=True, code=1))
        self.assertEqual(skill.read_text(), "mine")
        self.assertFalse((self.root / ".claude").exists())

    def test_guide(self):
        for steps in [["q"], ["a", "", "q"], [EOFError]]:
            with patch("builtins.input", side_effect=steps):
                self.init(tty=True)
        self.assertFalse(list(self.root.iterdir()))
        with (
            patch("builtins.input", side_effect=["?", "a", "2", "", "b", "", "y"]),
            patch("shutil.get_terminal_size", return_value=os.terminal_size((34, 20))),
        ):
            self.assertIn("Setup complete", self.init(tty=True))
        with (
            patch("builtins.input", side_effect=["", "y"]),
            patch("shutil.which", return_value="/bin/claude"),
        ):
            self.assertIn("dailies run APP-42 claude", self.init(tty=True))

    def test_handoff(self):
        self.cmd("plan", "W", "Title", "--project", "App")
        previous = None
        for name, p in assistants.PROVIDERS.items():
            exe = self.root / p.command[0]
            exe.write_text(
                '#!/bin/sh\nprintf \'%s\\n\' "$DAILIES_DB" "$DAILIES_USER" "$DAILIES_PROJECT" "$DAILIES_AGENT" "$DAILIES_FEATURE" "$DAILIES_SESSION" "$@" > "$DAILIES_DB.out"\n'
            )
            exe.chmod(0o700)
            args = ["--from", previous] if previous else []
            if name != "copilot":
                args.extend(["--handoff", "Next"])
            self.cmd(
                "run", "W", "ghcp" if name == "copilot" else name, *args, "--", "--flag", "private prompt"
            )
            lines = (self.root / "local.db.out").read_text().splitlines()
            self.assertEqual(lines[:5], [str(self.db), "Sam", "App", p.name, "W"])
            previous = lines[5]
            self.assertTrue(previous.startswith(name + "-"))
            self.assertEqual(lines[6:], [*p.command[1:], "--flag", "private prompt"])
        history = self.cmd("changelog", "W", "--json")
        self.assertNotIn("private prompt", history)
        self.assertEqual(json.loads(history)["entries"][0]["label"], "End")

    def test_failures(self):
        with self.assertRaisesRegex(Error, "Cannot find"):
            self.cmd("run", "W", "codex")
        store = Store(self.db)
        with (
            closing(store.db),
            patch("shutil.which", return_value="codex"),
            redirect_stderr(io.StringIO()) as err,
        ):

            def launch(proc):
                return assistants.launch(store, "W", "codex", "Sam", None, None, None, [], spawn=proc)

            with self.assertRaisesRegex(Error, "Unknown"):
                launch(Mock())
            self.cmd("plan", "W", "Title")
            for proc, code in [
                (Mock(return_value=Mock(wait=Mock(return_value=-15))), 143),
                (Mock(return_value=Mock(wait=Mock(return_value=2))), 2),
                (Mock(side_effect=KeyboardInterrupt), 130),
                (Mock(side_effect=OSError), 127),
            ]:
                self.assertEqual(launch(proc), code)
                self.assertEqual(store.read("W").events[-1]["action"], "stop")
            self.cmd("add", "W", "Work")

            def claim(*args, **kwargs):
                self.cmd("start", "W", "1", "--agent", "Codex")
                return Mock(wait=Mock(return_value=0))

            self.assertEqual(launch(claim), 1)
            self.assertIn("Could not close", err.getvalue())

    def test_preview_notes(self):
        history = json.loads(self.cmd("changelog", "--json"))["releases"]
        versions = [item["version"] for item in history]
        index = versions.index("0.5.1.dev2")
        current, previous = history[index : index + 2]
        self.assertEqual(
            (previous["version"], previous["date"], previous["status"]),
            ("0.5.1.dev1", "2026-12-15", "Preview"),
        )
        self.assertIn("Dependency impact", current["issues"])
        self.assertNotIn("Dependency impact", previous["issues"])
        self.assertIn("Dependency impact", self.cmd("changelog", "--search", "#320"))

    def test_notes(self):
        self.assertIn("What’s new", self.cmd("changelog", tty=True))
        self.assertIn("releases", json.loads(self.cmd("changelog", "--json")))
        latest = json.loads(self.cmd("changelog", "--latest", "--json"))["releases"]
        self.assertEqual(len(latest), 1)
        self.assertIn(latest[0]["date"], self.cmd("changelog", "--latest"))
        match = self.cmd("changelog", "--search", "#60")
        self.assertIn("Waiting on you", match)
        self.assertIn("1 entry", match)
        self.assertIn("No matching changes", self.cmd("changelog", "--search", "zz-missing"))
        with self.assertRaisesRegex(Error, "product"):
            self.cmd("changelog", "W", "--latest")
        self.assertIn("STEP STARTED", self.cmd("changelog", "--demo"))
        self.assertFalse(self.db.exists())
        with self.assertRaisesRegex(Error, "Unknown"):
            self.cmd("changelog", "W")
        self.cmd("plan", "W", "Title")
        self.cmd("note", "W", "Customer approved")
        with self.assertRaisesRegex(Error, "limit"):
            self.cmd("changelog", "W", "--limit", "0")
        self.assertEqual(
            json.loads(self.cmd("changelog", "W", "--limit", "1", "--json"))["entries"][0]["text"],
            "Customer approved",
        )
        entry = changelog.entry(None, dict(kind="stage", at=0, decision={"rollout": 9}))
        self.assertIn("rollout 9", entry["text"])

    def test_failed_launch_releases_only_its_handoff(self):
        self.cmd("plan", "W", "Title")
        self.cmd("session", "W", "start", "first", "--agent", "Planner")
        self.cmd("session", "W", "handoff", "first", "--agent", "Planner", "--note", "Verify the draft")
        exe = self.root / "codex"
        exe.write_text("#!/missing/interpreter\n")
        exe.chmod(0o700)
        args = ("run", "W", "codex", "--from", "first")
        self.cmd(*args, code=127)
        self.assertIn("Verify the draft", self.cmd("attention", "W"))
        exe.write_text("#!/bin/sh\nexit 127\n")
        self.cmd(*args, code=127)
        with self.assertRaisesRegex(Error, "unclaimed"):
            self.cmd(*args)
        store = Store(self.db)
        with closing(store.db):
            f = store.read("W")
            failures = [e for e in f.events if e.get("launch_failed")]
            self.assertEqual(len(failures), 1)
            self.assertEqual(failures[0]["action"], "stop")
            self.assertEqual(f.sessions["first"]["successor"], f.events[-1]["session"])
            self.assertNotEqual(failures[0]["session"], f.events[-1]["session"])

    def test_foreground_interrupt(self):
        self.cmd("plan", "W", "Title")
        exe = self.root / "codex"
        for handles, code in [(True, 0), (False, 130)]:
            # The wrapper and stand-in share an isolated terminal process group.
            handler = "lambda *_: None" if handles else "signal.SIG_DFL"
            exe.write_text(
                f"#!{sys.executable}\n"
                "import os,signal,time\n"
                "assert os.getpgrp()==os.getppid()\n"
                f"signal.signal(signal.SIGINT,{handler})\n"
                "os.killpg(os.getpgrp(),signal.SIGINT)\n"
                "time.sleep(0.5)\nprint('finished')\n"
            )
            exe.chmod(0o700)
            result = subprocess.run(
                [sys.executable, "-B", "-m", "dailies", "run", "W", "codex"],
                start_new_session=True,
                capture_output=True,
                text=True,
                timeout=12,
            )
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertEqual("finished" in result.stdout, handles)
            self.assertIn(" · end" if handles else " · stop", result.stderr)
        child = Mock()
        child.wait.side_effect = [KeyboardInterrupt, 0]
        with patch.object(signal, "getsignal", return_value=signal.SIG_IGN):
            self.assertEqual(assistants.wait_for_assistant(child), 0)
        self.assertEqual(child.wait.call_count, 2)

    def test_interrupt_as_waitpid_returns_keeps_exit_status(self):
        waitpid = os.waitpid

        def interrupt_after_reap(pid, flags):
            result = waitpid(pid, flags)
            if result[0] == pid:
                signal.raise_signal(signal.SIGINT)
            return result

        old = signal.signal(signal.SIGINT, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGINT, old)
        with subprocess.Popen([sys.executable, "-c", "raise SystemExit(7)"]) as child:
            with patch.object(os, "waitpid", interrupt_after_reap):
                self.assertEqual(assistants.wait_for_assistant(child), 7)
        self.assertIs(signal.getsignal(signal.SIGINT), signal.default_int_handler)

    def test_history_disambiguates_duplicate_names(self):
        self.cmd("plan", "W", "Title")
        for group, number, outcome in [("Web", "2", "pass"), ("API", "4", "fail")]:
            self.cmd("add", "W", "Smoke", "--group", group, "--test")
            self.cmd("result", "W", number, outcome, "Run")
        text = self.cmd("changelog", "W")
        self.assertIn("#2 Smoke · pass", text)
        self.assertIn("#4 Smoke · fail", text)
        entries = json.loads(self.cmd("changelog", "W", "--json"))["entries"]
        self.assertEqual([e["task_id"] for e in entries if e["kind"] == "result"], [4, 2])
        self.assertNotIn("task_id", entries[-1])
