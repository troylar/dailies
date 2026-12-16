"""Acceptance tests for the disconnected managed-policy pilot."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from datetime import date
from importlib.util import find_spec
from pathlib import Path
from threading import Barrier, Event
from unittest.mock import patch

import yaml

from dailies import (
    artifacts,
    cli,
    dashboard,
    file_limits,
    policy,
    recovery,
    reports,
    rollouts,
    sharing,
    vault,
    web,
)
from dailies.policy import ConfigError
from dailies.storage import Store
from dailies.tracker import Error

HEAD = "a" * 40
REF = "org/portal#7"
EXPIRES = date(2099, 1, 1)


def rules(revision="7", source="human"):
    return dict(
        revision=revision,
        stages=["build", "review", "release"],
        review={"stage": "review", "checks": {"tests": {"source": source, "weight": 10}}},
    )


class PolicyPilot(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.key = self.path / "test.dailies-key"
        self.public = rollouts.generate(self.key)["public_key"]
        self.first = {"trust": self.public, "checkpoint": 41}
        self.now = 1_900_000_000
        self.db = self.path / "first.db"
        self.a = self.open(self.db)
        self.b = self.open(self.path / "second.db")
        self.one = self.bundle(41)
        self.two = self.bundle(42, rules("8", "ci"))
        self.three = self.bundle(43)

    def open(self, file):
        store = Store(file, clock=lambda: self.now)
        self.addCleanup(store.db.close)
        return store

    def config(self, profile, team="web"):
        file = self.path / "rules.yaml"
        file.write_text(yaml.safe_dump(dict(version=1, teams={team: profile})))
        return file

    def bundle(self, n, profile=None, *, team="web", keep=None, reason="Review", file=None):
        name = self.path / (file or str(n))
        rollouts.sign(
            "Portal",
            self.config(profile or rules(), team),
            team,
            n,
            EXPIRES,
            reason,
            self.key,
            name,
            keep or [],
        )
        return name

    def apply(self, store, path, **kw):
        return rollouts.activate(store, "Portal", path, **kw)

    def test_workflow_inspection_after_policy_supplies_stages(self):
        self.a.write("A", "plan", "Sam", title="Demo", project="Portal")
        self.apply(self.a, self.one, **self.first)
        self.a.write("A", "stage", "Sam", name="build")
        with patch.dict(os.environ, DAILIES_DB=str(self.db)), redirect_stdout(io.StringIO()) as out:
            cli.main(["workflow", "A", "--json"])
        self.assertIsNone(json.loads(out.getvalue())["state"])

    def test_project_budget_across_issues(self):
        cap = dict(rules(), attachments={"max_project_mib": 2})
        self.apply(self.a, self.bundle(41, cap, file="cap"), **self.first)
        for key in ("A", "B", "C"):
            self.a.write(key, "plan", "Sam", title=key, project="Other" if key == "C" else "Portal")

        def usage():
            return web.view(self.db, "view=attachment-budget&key=A", None, False)[2]["usage"]

        self.assertEqual(usage()["stored_bytes"], 0)
        self.assertIsNone(web.view(self.db, "view=attachment-budget&key=C", None, False)[2]["usage"])
        sample = self.path / "file.txt"
        sample.write_bytes(b"a" * file_limits.MIB)
        for key in ("C", "A", "B", "A"):
            self.a.write(key, "attach", "Sam", add=str(sample))
        self.assertEqual(usage()["stored_bytes"], 2 * file_limits.MIB)
        self.assertEqual(usage()["remaining_bytes"], 0)
        self.assertTrue(usage()["warning"])
        with patch.object(file_limits, "project_usage", side_effect=AssertionError):
            web.view(self.db, "view=work&key=A", None, False)
        with patch.dict(os.environ, DAILIES_DB=str(self.db)), redirect_stdout(io.StringIO()) as out:
            cli.main(["attach", "A", "--limits"])
            cli.main(["attach", "A", "--limits", "--json"])
            self.assertEqual(json.loads(out.getvalue().splitlines()[-1])["project_usage"], usage())
            self.assertIn("0 bytes left", out.getvalue())
        old = artifacts.listing(self.a.db, "A")[0]["id"]
        sample.write_text("one more byte")
        before = self.a.latest_sequence()
        with self.assertRaisesRegex(Error, "Project attachment"):
            self.a.write("A", "attach", "Sam", add=str(sample), base=old, reason="Update")
        self.assertEqual(self.a.latest_sequence(), before)
        self.assertTrue(all(i["status"] == "current" for i in artifacts.listing(self.a.db, "A")))
        self.apply(self.a, self.bundle(44, dict(rules("8"), attachments={"max_project_mib": 1})))
        self.assertEqual(usage()["over_bytes"], file_limits.MIB)
        with redirect_stdout(io.StringIO()) as out:
            artifacts.budget(self.a, "A", None, False)
            self.assertIn("bytes over limit", out.getvalue())
            self.assertIn("New files paused", out.getvalue())
        with self.assertRaisesRegex(Error, "Project attachment"):
            self.a.write("B", "attach", "Sam", add=str(sample))
        self.assertEqual(artifacts.verified(self.a.db, "A", old), b"a" * file_limits.MIB)
        self.a.write("A", "attach", "Sam", remove=old)
        self.assertEqual(usage()["over_bytes"], file_limits.MIB)
        self.a.write("A", "attach", "Sam", remove=artifacts.listing(self.a.db, "A")[0]["id"])
        self.assertEqual(usage()["over_bytes"], 0)

    def test_inconsistent_attachment_owner_holds_budget_until_rebuilt(self):
        profile = dict(rules(), attachments={"max_project_mib": 1})
        self.apply(self.a, self.bundle(41, profile, file="cap"), **self.first)
        for key in ("A", "B"):
            self.a.write(key, "plan", "Sam", title=key, project="Portal")
        sample = self.path / "file.txt"
        sample.write_bytes(b"a" * file_limits.MIB)
        self.a.write("A", "attach", "Sam", add=str(sample))
        for damage in ("DELETE FROM summaries", "UPDATE summaries SET project='Wrong'"):
            with self.a.db as db:
                db.execute(damage + " WHERE feature='A'")
            with self.assertRaisesRegex(Error, "summary"):
                self.a.write("B", "attach", "Sam", add=str(sample))
            self.assertEqual(artifacts.listing(db, "B"), [])
            with db:
                db.execute("BEGIN IMMEDIATE")
                self.a.rebuild_summaries()
        with self.assertRaisesRegex(Error, "Project attachment"):
            self.a.write("B", "attach", "Sam", add=str(sample))

    def test_project_budget_race_and_legacy(self):
        profile = dict(rules(), attachments={"max_project_mib": 1})
        self.apply(self.a, self.bundle(41, profile, file="cap"), **self.first)
        for key in ("A", "B"):
            self.a.write(key, "plan", "Sam", title=key, project="Portal")
        with self.a.db as db:
            artifacts.ensure_table(db)
            db.execute("INSERT INTO attachments VALUES('legacy','A','old.txt','digest',?)", (b"a",))
        sample = self.path / "file.txt"
        sample.write_bytes(b"a" * file_limits.MIB)
        with self.assertRaisesRegex(Error, "Project attachment"):
            artifacts.budget(self.a, "B", sample, True)
        sample.write_bytes(b"a" * (file_limits.MIB - 1))

        barrier = Barrier(2)

        def writer(key):
            store = Store(self.db, clock=lambda: self.now)
            with closing(store.db):
                barrier.wait(10)
                try:
                    store.write(key, "attach", "Sam", add=str(sample))
                except Error as exc:
                    self.assertIn("Project attachment", str(exc))
                    return False
                return True

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(writer, ["A", "B"])), 1)
        self.assertEqual(
            file_limits.project_usage(self.a.db, "Portal", 1, 80)["stored_bytes"], file_limits.MIB
        )
        for candidate in (rules(), dict(rules(), attachments={"max_project_mib": 2})):
            with self.assertRaisesRegex(ConfigError, "Attachment baseline"):
                rollouts.enforce_baseline(profile, candidate)
        for value in [None, True, 0, 2**32 + 1]:
            with self.assertRaises(ConfigError):
                policy.validate(dict(rules(), attachments={"max_project_mib": value}))

    def test_storage_rules_override_kept_delivery_profile(self):
        self.apply(self.a, self.one, **self.first)
        self.a.write("A", "plan", "Riley", title="Example", project="Portal")
        digest = self.a.read("A").profile["digest"]
        sample = self.path / "file"
        sample.write_text("Example")
        self.a.write("A", "attach", "Riley", add=str(sample))
        newer = self.bundle(44, dict(rules("10"), attachments={"enabled": False}), keep=[digest])
        self.apply(self.a, newer)
        self.assertEqual(self.a.read("A").profile["digest"], digest)
        with self.assertRaisesRegex(Error, "paused"):
            self.a.write("A", "attach", "Riley", add=str(sample))
        from dailies import artifacts

        self.assertEqual(len(artifacts.listing(self.a.db, "A")), 1)

    def ready(self, store, key="W"):
        store.write(key, "plan", "Sam", title="Editor", project="Portal")
        store.write(key, "stage", "Sam", name="build")
        store.write(key, "pr", "Sam", ref=REF, head=HEAD)
        self.review(store, key, "human")
        store.write(key, "stage", "Sam", name="review")

    def review(self, store, key, source):
        store.write(
            key,
            "review",
            "Sam",
            ref=REF,
            head=HEAD,
            check="tests",
            source=source,
            outcome="pass",
            detail="Run 17",
        )

    def gate(self, store, key="W"):
        return reports.overview(store.read(key), self.now)["gate"]

    def test_restore_pause_requires_all_policy_confirmations(self):
        other = self.path / "second-package"
        rollouts.sign("Mobile", self.config(rules()), "web", 41, EXPIRES, "Review", self.key, other, [])
        rollouts.activate(self.a, "Mobile", other, **self.first)
        self.apply(self.a, self.one, **self.first)
        self.ready(self.a)
        backup = self.path / "old.db"
        recovery.snapshot(self.db, backup)
        self.apply(self.a, self.two)
        self.apply(self.a, self.three)
        restored = self.path / "new.db"
        with patch("dailies.storage.time.time", return_value=self.now):
            recovery.snapshot(backup, restored, restore=True)
        store = self.open(restored)

        def manage(action="status", uid=None, as_json=True):
            with redirect_stdout(io.StringIO()) as output:
                sharing.command(store, "Sam", action, uid, as_json)
            return json.loads(output.getvalue()) if as_json else output.getvalue()

        uid = manage()["pauses"][0]["id"]
        incident = manage("pause")["reference"]
        self.assertEqual(manage("resume", incident)["pending_projects"], ["Mobile", "Portal"])
        with self.assertRaisesRegex(ConfigError, "checkpoint"):
            self.apply(store, self.one, checkpoint=43)
        self.apply(store, self.three, checkpoint=43, preview=True)
        with self.assertRaisesRegex(Error, "checkpoint"):
            manage("resume", uid)
        self.apply(store, self.three, checkpoint=43)
        self.assertEqual(manage()["pending_projects"], ["Mobile"])
        self.assertIn("Mobile", manage(as_json=False))
        with self.assertRaisesRegex(Error, "checkpoint"):
            manage("resume", uid)
        rollouts.activate(store, "Mobile", other, checkpoint=41)
        with self.assertRaisesRegex(Error, "paused"):
            sharing.permit(store)
        self.assertEqual(manage("resume", uid)["publication"], "available")
        sharing.permit(store)

    def test_disconnected_clients_rollback_and_replay(self):
        for store in (self.a, self.b):
            self.apply(store, self.one, **self.first)
            self.ready(store)
            store.write("W", "note", "Sam", detail="Ready to ship")
            self.assertTrue(self.gate(store)["passed"])
        originals = {store: store.read("W").events for store in (self.a, self.b)}
        original = originals[self.a]
        self.assertNotEqual(original[-1]["nonce"], originals[self.b][-1]["nonce"])
        self.assertEqual(original[:-1], originals[self.b][:-1])
        self.assertEqual(original[-1], dict(originals[self.b][-1], nonce=original[-1]["nonce"]))
        preview = self.apply(self.a, self.two, preview=True)
        self.assertEqual(preview["open"], 1)
        self.assertEqual(preview["passes_reset"], 1)
        self.assertEqual(preview["changed"], ["tests"])
        self.assertEqual(self.a.read("W").events, original)
        self.apply(self.a, self.two)
        self.assertFalse(self.gate(self.a)["passed"])
        with self.assertRaisesRegex(Error, "Expected ci"):
            self.review(self.a, "W", "human")
        with self.assertRaisesRegex(Error, "checks outstanding"):
            self.a.write("W", "stage", "Sam", name="release")
        self.review(self.a, "W", "ci")
        for store in (self.a, self.b):
            self.apply(store, self.three)
            self.assertFalse(self.gate(store)["passed"])
            self.assertEqual(store.read("W").events[: len(original)], originals[store])
            seq = store.latest_sequence()
            self.assertEqual(self.apply(store, self.three)["result"], "unchanged")
            with self.assertRaisesRegex(ConfigError, "Older"):
                self.apply(store, self.two)
            self.assertEqual(store.latest_sequence(), seq)
            self.review(store, "W", "human")
            stage = store.write("W", "stage", "Sam", name="release")[0]
            self.assertEqual(stage["decision"]["rollout"], 43)
            self.assertEqual(stage["decision"]["prs"][0]["checks"][0]["evidence"]["detail"], "Run 17")
            self.assertEqual(stage["decision"]["assurance"], "local")
        self.assertEqual(self.gate(self.a), self.gate(self.b))

    def test_project_binding_baseline_and_pinning(self):
        baseline = self.config(rules(), "org")
        self.apply(self.a, self.one, **self.first, baseline=baseline)
        self.ready(self.a)
        before = self.gate(self.a)
        with self.assertRaisesRegex(Error, "Managed"):
            self.a.write(
                "X", "plan", "Sam", title="Other", project="Portal", profile={"stages": ["release"]}
            )
        with self.assertRaisesRegex(Error, "Managed"):
            self.a.defaults("Portal", ["release"])
        with self.assertRaisesRegex(ConfigError, "already"):
            self.apply(self.a, self.two, **self.first)
        with self.assertRaisesRegex(ConfigError, "Required check"):
            self.apply(self.a, self.two)
        self.assertFalse(self.gate(self.a)["passed"])
        extra = rules("9")
        extra["review"]["checks"]["design"] = {"weight": 5, "source": "human"}
        self.apply(self.a, self.bundle(44, extra, keep=[before["digest"]]))
        self.assertEqual(self.gate(self.a)["revision"], "7")
        self.a.write("X", "plan", "Sam", title="New", project="Portal")
        self.assertEqual(self.gate(self.a, "X")["revision"], "9")
        self.a.write("Y", "plan", "Sam", title="Personal")
        self.assertFalse(self.a.read("Y").profile)
        self.assertIsNone(self.gate(self.a, "Y"))

    def test_required_order_workflows_and_review(self):
        base = rules()
        base["workflows"] = {"main": ["design", "test"]}
        rollouts.enforce_baseline({"stages": ["review"]}, base)
        rollouts.enforce_baseline(base, base)
        for candidate in (
            dict(base, stages=["review", "build", "release"]),
            rules(),
            dict(base, review=dict(base["review"], stage="release")),
            dict(base, review=dict(base["review"], block_changes=False)),
        ):
            with self.subTest(candidate=candidate), self.assertRaises(ConfigError):
                rollouts.enforce_baseline(base, candidate)

    def test_fork_holds_until_higher_signed_policy(self):
        self.apply(self.a, self.one, **self.first)
        self.ready(self.a)
        self.ready(self.a, "D")
        self.a.write("D", "stage", "Sam", name="release")
        done = self.a.read("D").events
        fork = self.bundle(41, reason="Other", file="fork")
        with self.assertRaisesRegex(ConfigError, "Conflicting"):
            self.apply(self.a, fork)
        self.assertEqual(self.a.read("D").events, done)
        self.a.write("D", "stage", "Sam", name="release", reopen=True)
        for key in ("D", "W"):
            with self.assertRaisesRegex(Error, "Conflicting"):
                self.a.write(key, "stage", "Sam", name="release")
        with self.assertRaisesRegex(ConfigError, "on hold"):
            self.apply(self.a, self.one)
        with self.assertRaisesRegex(ConfigError, "reused"):
            self.apply(self.a, self.bundle(45, rules("7", "ci")))
        with self.assertRaisesRegex(ConfigError, "on hold"):
            self.apply(self.a, self.three)
        self.apply(self.a, self.bundle(46))
        self.assertIsNone(self.gate(self.a)["hold"])

    def test_package_identity_expiry_and_partial_delivery(self):
        with self.assertRaisesRegex(ConfigError, "First use"):
            self.apply(self.a, self.one)
        with self.assertRaisesRegex(ConfigError, "checkpoint"):
            self.apply(self.a, self.two, **self.first)
        with self.assertRaisesRegex(ConfigError, "signature"):
            self.apply(self.a, self.one, trust="00" * 32, checkpoint=41)
        with self.assertRaisesRegex(ConfigError, "another project"):
            rollouts.activate(self.a, "Other", self.one, **self.first)
        self.apply(self.a, self.one, **self.first)
        self.ready(self.a)
        with self.assertRaisesRegex(ConfigError, "Team binding"):
            self.apply(self.a, self.bundle(45, team="api"))
        broken = self.path / "broken"
        for raw in (b"{", self.two.read_bytes().replace(b"Review", b"Changed")):
            broken.write_bytes(raw)
            with self.assertRaisesRegex(ConfigError, "signature"):
                self.apply(self.a, broken)
            self.assertTrue(self.gate(self.a)["passed"])
        cache = {}
        self.a.refresh(cache)
        self.now = self.gate(self.a)["expires"]
        self.assertFalse(reports.choose(cache, False, self.now)[0]["gate"]["passed"])
        with self.assertRaisesRegex(ConfigError, "expired"):
            self.apply(self.b, self.one, **self.first)
        with self.assertRaisesRegex(Error, "expired"):
            self.a.write("W", "stage", "Sam", name="release")
        self.a.write("W", "note", "Sam", detail="Offline")
        self.assertEqual(self.a.read("W").events[-1]["detail"], "Offline")

    def test_crash_during_application_rolls_back_every_issue(self):
        self.apply(self.a, self.one, **self.first)
        for key in ("A", "B"):
            self.ready(self.a, key)
        seq = self.a.latest_sequence()
        with (
            patch.object(self.a, "publish", side_effect=[None, sqlite3.OperationalError("interrupted")]),
            self.assertRaises(sqlite3.OperationalError),
        ):
            self.apply(self.a, self.two)
        reopened = self.open(self.db)
        self.assertEqual(reopened.latest_sequence(), seq)
        self.assertEqual(rollouts.current(reopened.db, "Portal")["package"]["body"]["rollout"], 41)
        self.assertTrue(all(self.gate(reopened, k)["passed"] for k in ("A", "B")))

    def test_unstaged_plan_and_incompatible_stage_hold(self):
        for key in ("A", "B"):
            self.a.write(key, "plan", "Sam", title="Old", project="Portal")
        self.a.write("B", "stages", "Sam", names=["ship"])
        package = self.bundle(47, dict(rules(), workflows={"main": ["test"]}))
        result = self.apply(self.a, package, trust=self.public, checkpoint=47)
        self.assertEqual(result["held"], 1)
        self.assertEqual(self.a.read("A").flows["main"].names, ["test"])
        self.assertEqual(self.a.read("A").delivery.summary()["next"], "build")
        with self.assertRaisesRegex(Error, "Incompatible"):
            self.a.write("B", "stage", "Sam", name="ship")
        self.a.write("B", "note", "Sam", detail="Waiting")
        self.assertEqual(self.a.read("B").delivery.summary()["next"], "ship")

    def test_revalidate_managed_evidence_at_evaluation(self):
        self.apply(self.a, self.one, **self.first)
        self.ready(self.a)
        f = self.a.read("W")
        check = f.prs[REF]["checks"]["tests"]
        for field, value in (("source", "ci"), ("head", "b" * 40), ("digest", "old"), ("rollout", 39)):
            with self.subTest(field=field), patch.dict(check, {field: value}):
                self.assertFalse(policy.evaluate(f.profile, f.prs.values(), self.now)["passed"])

    def test_private_keys_and_no_overwrite(self):
        with self.assertRaises(FileExistsError):
            rollouts.generate(self.key)
        with self.assertRaises(FileExistsError):
            self.bundle(41)
        self.key.chmod(0o644)
        with self.assertRaisesRegex(ConfigError, "permissions"):
            self.bundle(55)
        self.key.chmod(0o600)
        self.key.write_bytes(b"partial")
        with self.assertRaisesRegex(ConfigError, "Ed25519"):
            self.bundle(55)

    def test_backup_before_schema_upgrade_preserves_source(self):
        old = self.path / "old.db"
        dest = sqlite3.connect(old)
        self.b.db.backup(dest)
        with closing(dest):
            dest.execute("DROP TABLE policy_rollouts")
            dest.execute("PRAGMA user_version=4")
        copy = self.path / "backup.db"
        recovery.snapshot(old, copy)
        with closing(sqlite3.connect(old)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 4)
        upgraded = self.open(copy)
        self.assertEqual(upgraded.db.execute("PRAGMA user_version").fetchone()[0], 6)
        with self.assertRaisesRegex(Error, "never replaced"):
            recovery.snapshot(old, copy)
        with self.assertRaisesRegex(Error, "existing"):
            recovery.snapshot(self.path / "missing", old)
        (self.path / "empty").touch()
        with self.assertRaisesRegex(Error, "supported"):
            recovery.snapshot(self.path / "empty", self.path / "other")

    def test_cli_recovery_and_live_surfaces(self):
        def cmd(*args, code=0):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli.main(list(map(str, args))) or 0, code)
            return out.getvalue()

        key = self.path / "admin.dailies-key"
        signed = self.path / "signed.json"
        backup = self.path / "wal-backup.db"
        restored = self.path / "restored.db"
        with (
            patch.dict(os.environ, DAILIES_DB=str(self.db), DAILIES_CONFIG="", DAILIES_TEAM=""),
            patch("dailies.storage.time.time", return_value=self.now),
        ):
            public = json.loads(cmd("policy", "keygen", key, "--json"))["public_key"]
            cmd(
                "policy",
                "sign",
                "Portal",
                "--team",
                "web",
                "--config",
                self.config(rules()),
                "--rollout",
                1,
                "--reason",
                "First",
                "--expires",
                EXPIRES,
                "--signing-key",
                key,
                "--output",
                signed,
            )
            initial = ["Portal", signed, "--trust", public, "--checkpoint", 1]
            self.assertIn("preview", cmd("policy", "preview", *initial))
            cmd("policy", "apply", *initial)
            self.assertIn("First", cmd("policy", "history", "Portal"))
            self.assertIn("2099", cmd("policy", "status", "Portal"))
            self.ready(self.a)
            self.assertIn("Local evaluation", cmd("gate", "W"))
            report = self.path / "report.md"
            cmd("publish", "W", "-o", report)
            self.assertIn("Local · rollout", report.read_text())
            f = self.a.read("W")
            data = reports.snapshot(f, "delivery", self.now, {})
            lines, _, _ = dashboard.screen([data], "W", data, "delivery", self.now, 120, 50)
            self.assertIn("Local · rollout", " ".join(lines))
            cmd("backup", backup)
            os.environ["DAILIES_DB"] = str(restored)
            cmd("restore", backup)
            self.assertIn("Restored database", cmd("gate", "W", code=1))
            self.assertIn("Restored database", cmd("attention"))
            with self.assertRaisesRegex(ConfigError, "checkpoint"):
                cmd("policy", "apply", "Portal", signed)
            cmd("policy", "apply", "Portal", signed, "--checkpoint", 1)
            self.assertNotIn("HOLD", cmd("gate", "W", code=1))
            self.assertTrue(self.gate(self.a)["passed"])

    def test_workflow_change_then_rollback_does_not_leave_phantom_steps(self):
        self.apply(self.a, self.one, **self.first)
        self.ready(self.a)
        package = self.bundle(48, dict(rules("9"), workflows={"factory": ["test"]}))
        self.assertEqual(self.apply(self.a, package)["held"], 1)
        self.assertFalse(self.a.read("W").flows)
        self.assertEqual(self.apply(self.a, self.bundle(49))["held"], 0)
        self.review(self.a, "W", "human")
        self.a.write("W", "stage", "Sam", name="release")
        self.assertTrue(self.a.read("W").delivery.finished)

    def test_concurrent_release_rechecks_after_rollout(self):
        self.apply(self.a, self.one, **self.first)
        self.ready(self.a)
        started = Event()

        def confirm():
            store = Store(self.db, clock=lambda: self.now)
            with closing(store.db):
                store.db.set_trace_callback(lambda sql: started.set() if sql == "BEGIN IMMEDIATE" else None)
                return store.write("W", "stage", "Sam", name="release")

        with ThreadPoolExecutor(max_workers=1) as pool:
            original = self.a.append

            def schedule(*args):
                nonlocal release
                release = pool.submit(confirm)
                self.assertTrue(started.wait(timeout=4))
                original(*args)

            release = None
            with patch.object(self.a, "append", side_effect=schedule):
                self.apply(self.a, self.two)
            with self.assertRaisesRegex(Error, "outstanding"):
                release.result(timeout=10)
        self.assertFalse(self.a.read("W").delivery.finished)
        self.assertEqual(self.gate(self.a)["rollout"], 42)

    def test_incomplete_summary_cannot_skip_a_new_gate(self):
        self.apply(self.a, self.one, **self.first)
        self.ready(self.a)
        with self.a.db:
            self.a.db.execute("DELETE FROM summaries WHERE feature='W'")
        self.apply(self.a, self.two)
        with self.assertRaisesRegex(Error, "out of sync"):
            self.a.write("W", "stage", "Sam", name="release")
        self.assertFalse(self.a.read("W").delivery.finished)

    @unittest.skipUnless(find_spec("sqlcipher3"), "Requires the SQLCipher test provider")
    def test_protected_restore_rebuilds_reviews(self):
        keys = {}
        ring = self.enterContext(patch.object(vault, "backend")).return_value
        ring.get_password.side_effect = lambda s, n: keys.get((s, n))
        ring.set_password.side_effect = lambda s, n, v: keys.update({(s, n): v})
        path = self.path / "work.vault"
        backup = self.path / "daily.backup.vault"
        restored = self.path / "new.vault"
        with redirect_stdout(io.StringIO()):
            vault.create(path)
        original = self.open(path)
        self.apply(original, self.one, **self.first)
        self.ready(original, "W")
        with original.db:
            original.db.execute("DELETE FROM summaries")
        recovery.snapshot(path, backup)
        with patch("dailies.storage.time.time", return_value=self.now):
            recovery.snapshot(backup, restored, restore=True)
        result = self.open(restored)
        self.assertTrue(self.gate(original, "W")["passed"])
        self.assertFalse(self.gate(result, "W")["passed"])
        self.assertEqual(self.apply(result, self.one, checkpoint=41)["open"], 1)
        self.assertFalse(self.gate(result, "W")["passed"])

    def test_restore_uses_history_instead_of_incomplete_summaries(self):
        self.apply(self.a, self.one, **self.first)
        for key in ("W", "X"):
            self.ready(self.a, key)
        with self.a.db:
            self.a.db.execute("DELETE FROM summaries WHERE feature='W'")
            self.a.db.execute("UPDATE summaries SET project='Wrong' WHERE feature='X'")
        backup = self.path / "backup.db"
        restored = self.path / "restored.db"
        recovery.snapshot(self.db, backup)
        before = backup.read_bytes()
        with patch("dailies.storage.time.time", return_value=self.now):
            recovery.snapshot(backup, restored, restore=True)
        r = self.open(restored)
        cache = {}
        r.refresh(cache, projects=["Portal"])
        self.assertEqual(set(cache), {"W", "X"})
        for key in cache:
            self.assertFalse(self.gate(r, key)["passed"])
            self.assertTrue(self.gate(self.a, key)["passed"])
        with r.db:
            r.db.execute("DELETE FROM summaries WHERE feature='W'")
        self.assertEqual(self.apply(r, self.one, checkpoint=41)["open"], 2)
        for key in cache:
            self.assertFalse(self.gate(r, key)["passed"])
            with self.assertRaisesRegex(Error, "checks outstanding"):
                r.write(key, "stage", "Sam", name="release")
            self.review(r, key, "human")
            r.write(key, "stage", "Sam", name="release")
        self.assertEqual(before, backup.read_bytes())
        self.assertEqual(self.a.db.execute("SELECT COUNT(*) FROM summaries").fetchone()[0], 1)

    def test_missing_lane_stays_held_across_recovery_and_repeated_rules(self):
        self.apply(self.a, self.one, **self.first)
        self.ready(self.a)
        profile = dict(rules("9"), workflows={"factory": ["test"]})
        package = self.bundle(48, profile)
        self.assertEqual(self.apply(self.a, package)["held"], 1)
        recovered = self.path / "copy.db"
        with patch("dailies.storage.time.time", return_value=self.now):
            recovery.snapshot(self.db, recovered, restore=True)
        r = self.open(recovered)
        self.assertEqual(self.apply(r, package, checkpoint=48)["held"], 1)
        again = self.bundle(49, profile)
        rollback = self.bundle(50)
        for store in (self.a, r):
            self.assertEqual(self.apply(store, again)["held"], 1)
            self.assertFalse(store.read("W").flows)
            self.assertEqual(self.apply(store, rollback)["held"], 0)
            self.review(store, "W", "human")
            store.write("W", "stage", "Sam", name="release")
            self.assertTrue(store.read("W").delivery.finished)

    def test_managed_defaults_show_effective_stages(self):
        self.a.defaults("Portal", ["obsolete"])
        self.apply(self.a, self.one, **self.first)
        self.ready(self.a)
        expected = [s["name"] for s in self.a.read("W").delivery.stages]
        self.assertEqual(self.a.defaults("Portal"), expected)
        out = io.StringIO()
        with patch.dict(os.environ, DAILIES_DB=str(self.db)), redirect_stdout(out):
            cli.main(["defaults", "Portal"])
            cli.main(["defaults", "Portal", "--json"])
        display, encoded = out.getvalue().splitlines()
        self.assertIn("rollout 41", display)
        self.assertNotIn("obsolete", display)
        self.assertEqual(json.loads(encoded), expected)


class AttachmentRules(unittest.TestCase):
    def test_baseline(self):
        base = dict(rules(), attachments={"max_revisions": 4, "reserve_mib": 100, "enabled": False})
        for update in ({"max_revisions": 5}, {"reserve_mib": 30}, {"enabled": True}):
            with self.assertRaisesRegex(ConfigError, "Attachment baseline"):
                rollouts.enforce_baseline(base, dict(rules(), attachments=base["attachments"] | update))
        for bad in (
            {"max_file_mib": True},
            {"max_revisions": 0},
            {"max_issue_mib": -1},
            {"unlimited": True},
            {"enabled": "no"},
        ):
            with self.assertRaises(ConfigError):
                policy.validate(dict(rules(), attachments=bad))
