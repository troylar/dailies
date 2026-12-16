"""Exercise setup comparisons in a synthetic home and independent repositories."""

import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import assistants, cli, environment, integrations
from dailies.tracker import Error


class Environment(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.one = self.home / "first"
        self.two = self.home / "second"
        self.one.mkdir()
        self.two.mkdir()
        self.db = self.home / "absent.db"
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), DAILIES_DB=str(self.db)))
        self.skill = Path(assistants.__file__).with_name("SKILL.md").read_bytes()

    def run_check(self, project, *args):
        with redirect_stdout(io.StringIO()) as out:
            status = cli.main(["environment", "--path", str(project), "--check", *args])
        self.assertFalse(self.db.exists())
        self.assertNotIn(str(self.home), out.getvalue())
        return status, out.getvalue()

    def write(self, root, relative, body):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return path

    def test_scope_changes_preserve_local_edits(self):
        for name, provider in assistants.PROVIDERS.items():
            self.write(self.one, provider.skill, self.skill)
            self.write(self.home, integrations.USER[name], integrations.config(name).encode())
        args = ["--hook-scope", "user", "--skill-scope", "project", "--json"]
        original = self.run_check(self.one, *args)
        self.assertEqual(original[0], 0)
        self.assertEqual(len(json.loads(original[1])["assistants"]), 5)
        self.assertEqual(self.run_check(self.one, "ghcp", "--hook-scope", "project")[0], 1)
        custom = self.write(self.two, assistants.PROVIDERS["codex"].skill, b"Local instructions stay here")
        self.write(self.two, integrations.PROJECT["codex"], integrations.config("codex").encode())
        code, out = self.run_check(self.two, "codex", "codex", *args)
        self.assertEqual(code, 1)
        (row,) = json.loads(out)["assistants"]
        self.assertEqual(row["skill"]["project"], "custom")
        self.assertEqual(row["hook"]["result"], "both scopes")
        self.assertNotIn("Local instructions", out)
        self.assertEqual(custom.read_bytes(), b"Local instructions stay here")
        self.assertEqual(self.run_check(self.one, *args), original)
        with self.assertRaises(Error):
            self.run_check(self.one, "invalid")
        with self.assertRaises(Error):
            self.run_check(self.home)

    def test_unrelated_shared_settings_do_not_duplicate_user_hooks(self):
        for name in ("claude", "codex"):
            self.write(self.home, integrations.USER[name], integrations.config(name).encode())
            self.write(self.one, assistants.PROVIDERS[name].skill, self.skill)
            for settings in (
                {"model": "local"},
                {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo done"}]}]}},
            ):
                body = json.dumps(settings).encode()
                path = self.write(self.one, integrations.PROJECT[name], body)
                code, output = self.run_check(self.one, name, "--hook-scope", "user", "--json")
                self.assertEqual(code, 0, output)
                self.assertEqual(json.loads(output)["assistants"][0]["hook"]["project"], "missing")
                self.assertEqual(path.read_bytes(), body)
            for body in (
                b'{"hooks":[]}',
                b'{"hooks":{},"hooks":{}}',
                b'{"disableAllHooks":true}',
                b'{"hooks":{"Stop":[{"hooks":[{"command":"Dailies custom"}]}]}}',
            ):
                path.write_bytes(body)
                self.assertEqual(self.run_check(self.one, name)[0], 1)

    def test_custom_dedicated_hook_files_still_need_review(self):
        for name in ("kiro", "copilot"):
            path = self.write(self.one, integrations.PROJECT[name], b"{}")
            code, output = self.run_check(self.one, name, "--json")
            self.assertEqual(code, 1)
            hook = json.loads(output)["assistants"][0]["hook"]
            self.assertEqual((hook["project"], hook["result"]), ("custom", "review"))
            self.assertEqual(path.read_bytes(), b"{}")

    def test_mixed_hooks_and_unknowns(self):
        hook = integrations.PROJECT["claude"]
        settings = json.loads(integrations.config("claude"))
        settings["model"] = "private-value"
        path = self.write(self.one, hook, json.dumps(settings).encode())
        _, output = self.run_check(self.one, "claude")
        self.assertIn("current", output)
        self.assertNotIn("private-value", output)
        path.write_bytes(integrations.config("claude", legacy=True).encode())
        self.assertIn("legacy", self.run_check(self.one, "claude")[1])
        path.write_bytes(b"unrecognized")
        self.assertIn("custom", self.run_check(self.one, "claude")[1])
        path.write_bytes(b"x" * (environment.LIMIT + 1))
        self.assertIn("unverified", self.run_check(self.one, "claude")[1])
        (self.two / ".claude").symlink_to(self.one / ".claude", target_is_directory=True)
        self.assertIn("unverified", self.run_check(self.two, "claude")[1])
        old = b"older"
        self.write(self.one, assistants.PROVIDERS["kiro"].skill, old)
        with patch.dict(assistants.SKILL_VERSIONS, {hashlib.sha256(old).hexdigest(): "0.4.0"}):
            self.assertIn("0.4.0", self.run_check(self.one, "kiro")[1])
        with patch.object(Path, "lstat", side_effect=PermissionError):
            self.assertEqual(environment.inspect(self.one, Path(hook)), "unverified")

    def test_git_location_only(self):
        with patch("dailies.live_tools.git", side_effect=subprocess.TimeoutExpired("git", 1)):
            self.assertEqual(environment.git_location(self.one), "unknown")
        for path, result in (
            (".git/hooks", "Git default"),
            (".custom", "inside project"),
            ("../global", "outside project"),
            ("", "unknown"),
        ):
            with patch("dailies.live_tools.git", side_effect=[path, ".git"]):
                self.assertEqual(environment.git_location(self.one), result)
