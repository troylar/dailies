"""Two publishers, one recipient and explicitly mapped private requirements."""

import io
import json
import os
import unittest
from contextlib import redirect_stdout
from importlib.util import find_spec
from unittest.mock import patch

from dailies import cli, dashboards, team, team_batches, team_checkpoints, team_combined, team_matches
from dailies.tracker import Error
from tests import test_team_batches, test_team_matches

NOW = 1780000010


@unittest.skipUnless(find_spec("sqlcipher3"), "Requires SQLCipher")
class Combined(unittest.TestCase):
    def setUp(self):
        m = self.m = test_team_matches.Matches()
        self.addCleanup(m.doCleanups)
        m.setUp()
        m.accept(m.b.two)
        m.query("save")
        self.db = m.store.db
        b = self.other = test_team_batches.Batches()
        self.addCleanup(b.doCleanups)
        b.setUp()
        b.keys = m.b.keys
        b.grant.update(
            recipient=m.b.grant["recipient"],
            stream="cccccccc-1111-2222-3333-444444444444",
            source="dddddddd-1111-2222-3333-444444444444",
            project="Support",
        )
        self.file = m.b.root / "support.yaml"
        self.files = [m.grant, self.file]

    def send(self, doc):
        team_batches.receive(self.db, self.other.grant, self.m.b.receiver, self.other.seal(doc))

    def enroll(self, local="WEB-1", ref="demo/api#42", **changes):
        b = self.other
        self.file.write_text(json.dumps(b.grant))
        event = dict(project=b.grant["project"], key="SUP-1", done=2)
        event.update(changes)
        b.one = b.batch(1, None, **event)
        self.send(b.one)
        self.save(local, ref, event["key"])

    def save(self, local, ref, key):
        team_matches.command(
            self.m.w,
            "save",
            local,
            ref,
            str(self.file),
            str(self.m.b.private),
            self.other.grant["stream"],
            key,
        )

    def check(self, *keys, files=None, text=False, now=NOW, summary=False):
        args = [
            "team-dependency",
            "combined",
            *(keys or ["WEB-1"]),
            "--recipient-key",
            str(self.m.b.private),
        ]
        if summary:
            args.append("--summary")
        for path in files or self.files:
            args.extend(["--grant", str(path)])
        with patch("time.time", return_value=now), redirect_stdout(io.StringIO()) as out:
            cli.main(args if text else [*args, "--json"])
        return out.getvalue() if text else json.loads(out.getvalue())

    def dashboard(self, base=0, **scope):
        doc = dict(version=1, title="Private release", widgets=["progress"], order="recent", scope=scope)
        dashboards.change(self.db, "Riley", NOW, dict(id="launch", op="save", base=base, definition=doc))

    def test_saved_selection(self):
        self.enroll()
        self.dashboard(issues=["WEB-1"])
        self.dashboard(1, projects=["App"])
        self.m.store.write("WEB-2", "plan", "Riley", title="New", project="App", refs=[])
        args = ("--dashboard", "launch")
        with patch.dict(os.environ, DAILIES_USER="Riley"):
            latest = self.check(*args)
            self.assertEqual(latest["selected"], ["WEB-1", "WEB-2"])
            self.assertEqual(latest["empty"], ["WEB-2"])
            dashboards.change(self.db, "Riley", NOW, dict(id="launch", op="pin", base=2, revision=1))
            before = self.db.total_changes
            self.assertEqual(latest, self.check(*args, "--revision", "2"))
            result = self.check(*args)
            self.assertEqual(result.pop("dashboard"), {"id": "launch", "revision": 1})
            self.assertEqual(result, self.check("WEB-1"))
            self.assertIn("Dashboard launch · Revision 1", self.check(*args, text=True))
            compact = self.check(*args, summary=True)
            self.assertEqual(compact.pop("dashboard"), {"revision": 1})
            self.assertEqual(compact, self.check(summary=True))
            self.assertIn("Dashboard · Revision 1", self.check(*args, text=True, summary=True))
            single = self.m.overview(*args)
            self.assertEqual(single.pop("dashboard"), {"id": "launch", "revision": 1})
            self.assertEqual(single, self.m.overview("WEB-1"))
            self.assertIn("Dashboard launch · Revision 1", self.m.overview(*args, text=True))
            self.assertEqual(before, self.db.total_changes)
            with self.assertRaisesRegex(Error, "Dashboard unavailable"):
                self.check(*args, "--user", "Pat")
            with self.assertRaisesRegex(Error, "revision unavailable"):
                self.check(*args, "--revision", "3")
            with self.assertRaisesRegex(Error, "separately"):
                self.check("WEB-1", *args)
            with self.assertRaisesRegex(Error, "only with"):
                self.m.overview("WEB-1", "--revision", "1")
            with self.assertRaisesRegex(Error, "50 distinct"):
                self.m.overview()

    def test_project_membership_must_agree_with_plans(self):
        self.enroll()
        self.m.store.write("OTHER-1", "plan", "Riley", title="Extra", project="Other", refs=[])
        self.m.store.write("OTHER-1", "depends", "Riley", add="demo/api#44", condition="Other team")
        self.dashboard(projects=["App"])
        args = ("--dashboard", "launch", "--user", "Riley")
        self.assertEqual(self.m.overview(*args)["selected"], ["WEB-1"])
        with self.db:
            self.db.execute("UPDATE summaries SET project='App' WHERE feature='OTHER-1'")
        for read in (self.check, self.m.overview):
            with self.assertRaisesRegex(Error, "membership"):
                read(*args)
        with self.db:
            self.db.execute("UPDATE summaries SET project='Other' WHERE feature='OTHER-1'")
        self.m.store.write("WEB-2", "plan", "Riley", title="App change", project="App", refs=[])
        with self.db:
            self.db.execute("DELETE FROM summaries WHERE feature='WEB-2'")
        with self.assertRaisesRegex(Error, "membership"):
            self.check(*args, summary=True)
        with self.db:
            self.m.store.rebuild_summaries()
        self.assertEqual(self.check(*args)["selected"], ["WEB-1", "WEB-2"])

    def test_whole_dashboard_or_nothing(self):
        self.enroll()
        args = ("--dashboard", "launch", "--user", "Riley")
        self.dashboard(issues=["WEB-1", "MISSING"])
        with self.assertRaisesRegex(Error, "Unknown local"):
            self.check(*args, summary=True)
        self.dashboard(1, projects=["App", "Missing"])
        with self.assertRaisesRegex(Error, "unmatched projects"):
            self.m.overview(*args)
        self.dashboard(2, projects=["App"])
        for i in range(2, 51):
            self.m.store.write(f"WEB-{i}", "plan", "Riley", title="Test", project="App", refs=[])
        self.assertEqual(self.check(*args)["counts"]["selected"], 50)
        self.m.store.write("WEB-51", "plan", "Riley", title="Extra", project="App", refs=[])
        with self.assertRaisesRegex(Error, "More than 50"):
            self.check(*args)
        self.dashboard(3, issues=["WEB-1"])
        self.assertEqual(self.check(*args)["counts"]["left"], 8)

    def test_agreement(self):
        self.enroll()
        before = self.db.total_changes
        result = self.check("WEB-1", "WEB-1")
        self.assertEqual(result, self.check(files=self.files[::-1]))
        self.assertEqual(result["schema"], "dailies.team-combined.v1")
        self.assertEqual(
            result["counts"], dict(selected=1, requirements=1, groups=1, fresh=1, done=2, total=10, left=8)
        )
        (group,) = result["groups"]
        self.assertEqual([r["key"] for r in group["reports"]], ["P-9", "SUP-1"])
        self.assertEqual([s["cursor"] for s in result["streams"]], [2, 1])
        self.assertEqual(len(group["requirements"]), 1)
        self.assertNotIn(str(self.file), str(result))
        plain = self.check(text=True)
        self.assertIn("2/10 tasks complete", plain)
        self.assertEqual(plain.count("Confirm contract"), 1)
        self.assertIn("Delivery unknown", plain)
        self.assertEqual(self.db.total_changes, before)

    def test_disagreement(self):
        self.enroll(done=3, at=NOW)
        result = self.check()
        self.assertEqual(result["groups"][0]["status"], "disputed")
        self.assertEqual(result["counts"]["total"], 0)
        self.assertNotIn("tasks complete", self.check(text=True))
        self.m.accept(self.m.b.three)
        self.assertEqual(self.check()["counts"]["done"], 3)

    def test_independent_same_label(self):
        self.m.store.write("WEB-2", "plan", "Riley", title="Web", project="App", refs=[])
        self.m.store.write("WEB-2", "depends", "Riley", add="demo/ui#43", condition="Check support")
        self.enroll("WEB-2", "demo/ui#43", key="P-9")
        result = self.check("WEB-1", "WEB-2")
        self.assertEqual(result["counts"]["groups"], 2)
        self.assertEqual(result["counts"]["done"], 4)
        self.assertNotIn("Check support", str(self.check()))

    def test_one_origin_two_streams(self):
        b = self.other
        b.publisher = self.m.b.publisher
        b.grant.update({k: self.m.b.grant[k] for k in ("public_key", "source", "project")})
        self.enroll(key="P-9")
        self.assertEqual(self.check()["counts"]["total"], 10)
        self.m.another()
        self.send(b.batch(2, b.one, key="P-10"))
        self.save("WEB-2", "demo/api#42", "P-10")
        combined = self.check("WEB-1", "WEB-2")
        self.assertEqual(combined["groups"][0]["status"], "disputed")
        self.assertEqual(combined["counts"]["fresh"], 0)

    def test_alias_and_status(self):
        self.enroll()
        self.m.another(ref="demo/other#3")
        self.assertEqual(len(self.check("WEB-1", "WEB-2")["groups"][0]["requirements"]), 2)
        for now, status in ((NOW + team.STALE, "stale"), (NOW - 20, "future")):
            result = self.check(now=now)
            self.assertEqual(result["groups"][0]["status"], status)
            self.assertEqual(result["counts"]["fresh"], 0)
        with self.db:
            self.db.execute(
                "DELETE FROM progress_events WHERE scope=?", (team_batches.contract(self.other.grant),)
            )
        self.assertIn("Missing", self.check(text=True))
        self.assertEqual(self.check()["counts"]["total"], 0)

    def test_unplanned(self):
        self.enroll(done=0, total=0)
        self.m.accept(self.m.b.batch(3, self.m.b.two, done=0, total=0))
        self.assertEqual(self.check()["groups"][0]["status"], "unplanned")

    def test_team_impact(self):
        self.enroll()
        self.m.store.write("WEB-2", "plan", "Riley", title="Second", project="App", refs=[])
        self.m.store.write("WEB-2", "depends", "Riley", add="local:WEB-1", condition="Confirm")
        args = ("WEB-1", "WEB-2", "--impact")
        result = self.check(*args)
        self.assertEqual(result["counts"]["left"], 8)
        self.assertEqual(result["impact"], self.m.overview(*args)["impact"])
        self.assertEqual(
            result["impact"]["ranking"],
            [
                dict(group=1, status="reported", direct=["WEB-1"], affected=["WEB-1", "WEB-2"]),
                dict(key="WEB-1", direct=["WEB-2"], affected=["WEB-2"]),
            ],
        )
        self.assertIn(
            "Group 1 · https://github.com/demo/api/issues/42 · reported · 2 affected",
            self.check(*args, text=True),
        )
        self.assertIn("Largest reach 2", self.check(*args, text=True, summary=True))
        summary = self.check(*args, summary=True)
        self.assertEqual(
            summary["impact"], dict(prerequisites=2, most_affected=2, cycle_members=0, excluded=0)
        )
        self.assertNotIn("WEB-", str(summary))
        self.assertEqual(self.check(*args, now=NOW + team.STALE)["impact"]["ranking"][0]["status"], "stale")
        self.assertEqual(self.check("WEB-2", "--impact")["impact"]["excluded"], 1)
        self.assertIn("No linked prerequisites", self.m.overview("WEB-2", "--impact", text=True))
        self.dashboard(projects=["App"])
        self.assertEqual(
            self.check("--dashboard", "launch", "--user", "Riley", "--impact")["impact"], result["impact"]
        )

    def test_separate(self):
        self.enroll()
        self.m.store.write("WEB-2", "plan", "Riley", title="Web", project="App", refs=[])
        self.m.store.write("WEB-1", "depends", "Riley", add="demo/ui#43", condition="New")
        self.m.store.write("WEB-1", "depends", "Riley", add="local:WEB-2", condition="Review")
        result = self.check("WEB-1", "WEB-2")
        self.assertEqual(result["empty"], ["WEB-2"])
        self.assertEqual({r["status"] for r in result["separate"]}, {"review", "local", "unmatched"})
        self.assertEqual(result["groups"], [])

    def test_gap_retirement(self):
        self.enroll()
        b = self.other
        two = b.batch(2, b.one, project="Support", key="SUP-1")
        self.send(b.batch(3, two, project="Support", key="SUP-1", done=2))
        self.assertEqual(
            self.check(), dict(schema=team_combined.SCHEMA, status="gap", batch=2, stream=b.grant["stream"])
        )
        self.assertNotIn("impact", self.check("WEB-1", "--impact"))
        self.assertIn("Check stream", self.check(text=True))
        self.send(two)
        self.send(two)
        self.assertEqual(self.check()["counts"]["done"], 2)
        self.send(b.batch(3, two, project="Support", key="SUP-1", done=1))
        self.assertEqual(self.check()["status"], "conflict")
        args = (self.m.w, "pilot", b.grant["public_key"])
        team_checkpoints.retire(*args, team_checkpoints.retire(*args, None)["confirmation"])
        self.assertEqual(
            self.check(), dict(schema=team_combined.SCHEMA, status="retired", stream=b.grant["stream"])
        )

    def test_selection(self):
        self.enroll()
        with self.assertRaisesRegex(Error, "2 to 16"):
            self.check(files=[self.file])
        with self.assertRaisesRegex(Error, "only once"):
            self.check(files=[self.file, self.file])
        with self.assertRaisesRegex(Error, "50 distinct"):
            self.check(*map(str, range(51)))
        self.file.write_text(json.dumps(dict(self.other.grant, exchange="another")))
        with self.assertRaisesRegex(Error, "one exchange"):
            self.check()
        self.file.write_text(json.dumps(dict(self.other.grant, recipient="0" * 64)))
        with self.assertRaisesRegex(Error, "recipient"):
            self.check()

    def test_changed_grant(self):
        self.enroll()
        a, b = [f.read_bytes() for f in self.files]
        with (
            patch.object(team, "read_regular", side_effect=[a, b, a, b"changed"]),
            self.assertRaisesRegex(Error, "Grant changed"),
        ):
            self.check()
        self.assertEqual(self.check(now=2000000001)["status"], "suspended")

    def test_source_collision(self):
        self.other.grant.update(source=self.m.b.grant["source"], project="Portal")
        self.enroll(key="P-9")
        (group,) = self.check()["groups"]
        self.assertEqual(group["reason"], "identity")
        self.assertIn("Check the saved mappings", self.check(text=True))

    def test_count_conflict_is_actionable(self):
        self.enroll(total=25)
        self.assertEqual(self.check()["groups"][0]["reason"], "counts")
        self.assertIn("reconcile their counts", self.check(text=True))

    def test_partial_reconfirmation(self):
        self.enroll(done=3)
        self.m.another()
        self.m.store.write("WEB-1", "depends", "Riley", add="demo/ui#43", condition="New")
        self.save("WEB-1", "demo/api#42", "SUP-1")
        result = self.check("WEB-1", "WEB-2")
        (group,) = result["groups"]
        self.assertEqual(group["status"], "disputed")
        self.assertEqual(len(group["reports"]), 2)
        self.assertEqual(result["counts"]["done"], 0)
        self.m.accept(self.m.b.three)
        self.assertEqual(self.check("WEB-1", "WEB-2")["groups"][0]["status"], "review")
        self.assertIn("Confirm again", self.check("WEB-1", "WEB-2", text=True))
        self.m.query("save")
        self.assertEqual(self.check("WEB-1", "WEB-2")["counts"]["done"], 3)

    def test_recipient_error(self):
        self.enroll()
        self.m.b.private = self.m.b.root / "private-path.key"
        with self.assertRaisesRegex(Error, "recipient key") as exc:
            self.check()
        self.assertNotIn("private-path", str(exc.exception))

    def test_overlapping_aliases(self):
        self.enroll()
        self.m.another(ref="demo/other#3")
        self.save("WEB-2", "demo/other#3", "SUP-1")
        self.assertEqual(self.check("WEB-1", "WEB-2")["counts"]["done"], 2)

    def test_summary(self):
        self.enroll()
        result = self.check(summary=True)
        self.assertEqual(result["counts"], self.check()["counts"])
        self.assertEqual(result["group_status"], {"reported": 1})
        self.assertIn("2/10 tasks complete", self.check(summary=True, text=True))
        for private in (
            "WEB-1",
            "Confirm contract",
            "P-9",
            "pilot",
            "Portal",
            "SUP-1",
            self.other.grant["stream"],
        ):
            self.assertNotIn(private, str(result))
            self.assertNotIn(private, self.check(text=True, summary=True))
        self.m.store.write("WEB-1", "depends", "Riley", add="demo/ui#43", condition="New")
        summary = self.check(summary=True)
        self.assertEqual(summary["separate_status"], {"review": 1, "unmatched": 1})
        self.assertEqual(summary["pending_reviews"], 2)
        self.assertIn("Matches to review 2", self.check(summary=True, text=True))
        self.assertEqual(self.check(now=2000000001, summary=True), self.check(now=2000000001))
