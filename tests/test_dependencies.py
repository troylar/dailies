"""Directed conditions, local alias changes and disconnected reports."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, dependencies, hierarchy, rollouts, team, team_checkpoints, web
from dailies.storage import Store
from dailies.tracker import IDLE, Error

REF = "https://jira.example.org/browse/API-42"


class Dependencies(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "local.db"
        self.folder = self.root / "reports"
        self.folder.mkdir()
        self.enterContext(
            patch.dict(os.environ, HOME=str(self.root), DAILIES_DB=str(self.path), DAILIES_SESSION="")
        )
        self.now = 1780000000
        self.local = self.make(self.path, "A", [])
        self.local.write("B", "plan", "Riley", title="Related", project="Two", refs=["demo/test#4"])

    def make(self, path, key, refs):
        store = Store(path, clock=lambda: self.now)
        self.addCleanup(store.db.close)
        store.write(key, "plan", "Riley", title="Issue", project="One", refs=refs)
        store.write(key, "add", "Riley", name="Step")
        return store

    def show(self, *args):
        with (
            patch("dailies.storage.time.time", return_value=self.now),
            redirect_stdout(io.StringIO()) as out,
        ):
            cli.main(["depends", *args])
        return out.getvalue()

    def add(self, key, ref):
        self.local.write(key, "depends", "Riley", add=ref, condition="Confirm contract")

    def read(self, key="A", *args):
        return json.loads(self.show(key, *args, "--json"))

    def test_tasks_on_dependency(self):
        self.local.write("A", "add", "Riley", name="Verify UI")
        output = self.show(
            "A", "--add", "local:B", "--condition", "Review API", "--task", "1", "--task", "2"
        )
        self.assertIn("#1 Step · todo", output)
        self.assertFalse(self.local.read("A").task(1).waits)
        self.local.write("A", "wait", "Riley", id=1, on="Sam", detail="Check privately")
        self.local.write("A", "start", "Riley", id=2)
        expected = self.read()["needs"][0]["requirements"]
        self.assertEqual(expected, self.read("B")["impact"]["items"][0]["requirements"])
        self.assertEqual(
            expected[0]["tasks"][0], dict(id=1, name="Step", status="waiting", on="Sam", since=self.now)
        )
        self.assertEqual(expected[0]["tasks"][1]["status"], "active")
        self.assertIn("waiting on Sam since", self.show("B"))
        self.assertNotIn("Check privately", self.show("B"))
        query = "key=B&dependencies=0"
        _, tag, response = web.view(self.path, query, None, True, sample_time=self.now)
        self.assertEqual(response["issue"]["hierarchy"]["dependencies"], self.read("B"))
        self.now += IDLE + 1
        self.assertEqual(self.read()["needs"][0]["requirements"][0]["tasks"][1]["status"], "stale")
        self.local.write("A", "wait", "Riley", id=1, detail="Other")
        self.assertIn("waiting since", self.show("A"))
        self.assertEqual(web.view(self.path, query, tag, True, sample_time=self.now)[0], 200)
        self.show("A", "--set-tasks", "local:B", "--task", "1")
        self.assertNotIn("#2 Verify UI", self.show("B"))
        self.local.write("A", "done", "Riley", id=1, detail="Verified")
        self.assertIn("#1 Step · done", self.show("B"))
        self.assertNotIn("waiting", self.show("B"))
        with self.local.db:
            self.local.rebuild_summaries()
        self.assertIn("#1 Step · done", self.show("B"))
        self.show("A", "--set-tasks", "local:B", "--whole-issue")
        self.assertNotIn("requirements", self.read()["needs"][0])
        self.assertNotIn("#1 Step", self.show("B"))

    def test_task_aliases_and_privacy(self):
        self.local.write("A", "add", "Riley", name="Internal work")
        self.show("A", "--add", REF, "--condition", "Check external", "--task", "2")
        self.add("A", "local:B")
        self.local.write("B", "link", "Riley", refs=[REF, "unqualified"])
        portfolio = web.view(self.path, "view=portfolio", None, True, sample_time=self.now)[2]
        self.assertNotIn("dependency_tasks", json.dumps(portfolio))
        self.local.write("A", "wait", "Riley", id=2, on="Private person", detail="Private wait")
        requirements = self.read()["needs"][0]["requirements"]
        self.assertEqual(requirements[0]["tasks"][0]["id"], 2)
        self.assertEqual(requirements[1]["tasks"], [])
        self.assertEqual(self.read("B")["impact"]["items"][0]["requirements"], requirements)
        self.assertIn("Check external", self.show("A"))
        snapshot = Path(team.publish(self.local, self.folder, ["One"], "Riley")["file"]).read_text()
        for text in [
            "Internal work",
            "Private person",
            "Private wait",
            "Check external",
            "dependency_tasks",
        ]:
            self.assertNotIn(text, snapshot)
        self.local.write("C", "plan", "Riley", title="Other", refs=[REF])
        self.assertNotIn("Private person", self.show("B"))
        self.assertIn("Private person", self.show("A"))
        self.show("A", "--remove", REF)
        self.assertNotIn("Private person", self.show("A"))

    def test_task_scope_validation(self):
        self.local.write("A", "add", "Riley", name="Child", parent=1)
        self.local.write("A", "add", "Riley", name="Third")
        self.add("A", "local:B")
        self.show("A", "--set-tasks", "local:B", "--task", "3")
        self.local.write("A", "drop", "Riley", id=3, detail="Removed")
        self.assertIn("#3 Third · dropped", self.show("B"))
        revision = self.local.latest_sequence()
        for args in [
            ("--task", "2"),
            ("--whole-issue",),
            ("--remove", "local:B", "--task", "2"),
            ("--set-tasks", "local:B"),
            ("--set-tasks", "local:B", "--task", "1"),
            ("--set-tasks", "local:B", "--task", "2", "--task", "2"),
            ("--set-tasks", "local:B", "--task", "2", "--whole-issue"),
            ("--set-tasks", "local:B", "--task", "3"),
            ("--set-tasks", "local:B", "--task", "999"),
            ("--set-tasks", REF, "--task", "2"),
        ]:
            with self.assertRaises(Error):
                self.show("A", *args)
        for tasks in ([[2]], [True], [2, 3], list(range(25))):
            with self.assertRaises(Error):
                self.local.write("A", "depends", "Riley", set_tasks="local:B", tasks=tasks)
        self.assertEqual(self.local.latest_sequence(), revision)
        self.show("A", "--set-tasks", "local:B", "--task", "2")
        self.local.write("A", "add", "Riley", name="Nested", parent=2)
        self.assertIn("#2 Child · group", self.show("B"))

    def test_local_and_replay(self):
        before = hierarchy.read(self.local, "A")
        self.assertIn(
            "Local · planning", self.show("A", "--add", "demo/test#4", "--condition", "Check readiness")
        )
        self.assertEqual(self.read("B")["blocks"], ["A"])
        with self.assertRaisesRegex(Error, "Already linked"):
            self.add("A", "local:B")
        with self.assertRaisesRegex(Error, "cycle"):
            self.add("B", "local:A")
        with self.local.db:
            self.local.rebuild_summaries()
        self.assertEqual(self.read()["needs"][0]["local"], "B")
        self.assertEqual(hierarchy.read(self.local, "A"), before)
        self.assertFalse(self.local.read("A").task(1).spans)
        file = team.publish(self.local, self.folder, ["One"], "Riley")["file"]
        self.assertNotIn("Check readiness", Path(file).read_text())
        self.assertEqual(self.read("A", "--remove", "demo/test#4")["needs"], [])
        self.assertFalse(self.read("B")["blocks"])

    def test_cycle_appears_later_and_alias_becomes_ambiguous(self):
        self.add("A", REF)
        self.add("B", "local:A")
        self.assertEqual(self.read()["needs"][0]["state"], "Unresolved")
        self.local.write("B", "link", "Riley", refs=[REF])
        self.assertEqual(self.read()["needs"][0]["state"], "Cycle")
        self.assertEqual(self.read("B")["cyclic"], ["A"])
        self.local.write("C", "plan", "Riley", title="Another", refs=[REF])
        self.assertEqual(self.read()["needs"][0]["state"], "Ambiguous")
        with self.assertRaisesRegex(Error, "Multiple"):
            self.add("C", REF)

    def test_late_alias_groups_conditions_without_discarding_evidence(self):
        self.add("A", "local:B")
        self.show("A", "--add", REF, "--condition", "Confirm API documentation")
        self.assertEqual(len(self.read()["needs"]), 2)
        self.local.write("B", "link", "Riley", refs=[REF])
        peer = self.make(self.root / "peer.db", "Peer", [REF])
        team.publish(peer, self.folder, ["One"], "Sam")
        args = ("--team-folder", str(self.folder))
        (node,) = self.read("A", *args)["needs"]
        self.assertEqual(node["local"], "B")
        self.assertEqual(node["state"], "Disputed")
        self.assertEqual([item["target"] for item in node["requirements"]], ["local:B", REF])
        self.assertIn("Confirm API documentation", self.show("A", *args))
        self.assertEqual(self.read("B")["blocks"], ["A"])
        self.show("A", "--remove", REF)
        (node,) = self.read()["needs"]
        self.assertNotIn("requirements", node)
        self.assertEqual(node["target"], "local:B")

    def test_downstream_alias_conditions_and_progress(self):
        self.add("A", "local:B")
        self.show("A", "--add", REF, "--condition", "Confirm API <v2>")
        self.local.write("B", "link", "Riley", refs=[REF])
        self.assertIn("Needs from B · Confirm API <v2>", self.show("B"))
        self.assertIn("0 of 1 task done", self.show("B"))
        self.local.write("A", "done", "Riley", id=1)
        (item,) = self.read("B")["impact"]["items"]
        self.assertEqual((item["done"], item["total"]), (1, 1))
        self.assertIn("1 of 1 task done", self.show("B"))
        self.local.write("A", "add", "Riley", name="Check")
        self.assertIn("1 of 2 tasks done", self.show("B"))
        self.assertEqual(item["conditions"], ["Confirm contract", "Confirm API <v2>"])
        self.local.write("C", "plan", "Riley", title="Another", refs=[REF])
        (item,) = self.read("B")["impact"]["items"]
        self.assertEqual(item["conditions"], ["Confirm contract"])
        self.assertNotIn("Confirm API", self.show("B"))

    def test_signed_dependency_evidence_requires_a_current_publisher(self):
        self.add("A", REF)
        peer = self.make(self.root / "peer.db", "Peer", [REF])
        private = self.root / "key"
        public = rollouts.generate(private)["public_key"]
        publication = team.publish(peer, self.folder, ["One"], "Sam", exchange="pilot", signing_key=private)
        trust = self.root / "trust.yaml"
        entry = dict(owner="Sam", projects=["One"], public_key=public, minimum_revision=1)
        config = dict(version=1, exchange="pilot", publishers={publication["source"]: entry})
        trust.write_text(json.dumps(config))
        options = ("--team-folder", str(self.folder), "--team-trust", str(trust))
        signed = self.read("A", *options)["needs"][0]
        self.assertEqual(signed["reporters"], ["Sam"])
        config["publishers"].clear()
        trust.write_text(json.dumps(config))
        withheld = self.read("A", *options)["needs"][0]
        self.assertEqual(withheld["state"], "Team evidence unavailable")
        self.assertNotIn("reporters", withheld)

    def test_retired_signer_cannot_supply_dependency_evidence_under_an_alias(self):
        self.add("A", REF)
        trust = self.root / "trust.yaml"
        publishers = {}
        for label in ("Sam", "Second", "Riley"):
            peer = self.make(self.root / f"{label}.db", label, [REF])
            key = self.root / ("new.key" if label == "Riley" else "old.key")
            if label != "Second":
                public = rollouts.generate(key)["public_key"]
            if label == "Sam":
                old = public
            receipt = team.publish(peer, self.folder, ["One"], label, exchange="pilot", signing_key=key)
            publishers[receipt["source"]] = dict(
                owner=label, projects=["One"], public_key=public, minimum_revision=1
            )
        trust.write_text(json.dumps(dict(version=1, exchange="pilot", publishers=publishers)))
        reader = team.Folder(self.folder, trust, workspace=self.path)
        self.assertEqual(len(reader.read(self.now)[0]), 3)
        token = team_checkpoints.retire(self.path, "pilot", old, None)["confirmation"]
        team_checkpoints.retire(self.path, "pilot", old, token)
        self.assertEqual([d["owner"] for d in reader.read(self.now)[0]], ["Riley"])
        self.assertEqual(reader.checkpoint(self.now)["observed"], 1)
        result = self.read("A", "--team-folder", str(self.folder), "--team-trust", str(trust))
        self.assertEqual(result["needs"][0]["state"], "Team evidence unavailable")
        self.assertNotIn("reporters", result["needs"][0])
        for source, entry in list(publishers.items()):
            if entry["public_key"] == old:
                del publishers[source]
                for snapshot in self.folder.glob(f"dailies-{source}-*.json"):
                    snapshot.unlink()
        trust.write_text(json.dumps(dict(version=1, exchange="pilot", publishers=publishers)))
        result = self.read("A", "--team-folder", str(self.folder), "--team-trust", str(trust))
        self.assertEqual(result["needs"][0]["reporters"], ["Riley"])

    def test_signed_checkpoint_applies_to_normal_dependency_reads(self):
        self.add("A", REF)
        peer = self.make(self.root / "peer.db", "Peer", [REF])
        key = self.root / "publisher.key"
        public = rollouts.generate(key)["public_key"]
        first = team.publish(peer, self.folder, ["One"], "Sam", exchange="pilot", signing_key=key)
        peer.write("Peer", "done", "Sam", id=1)
        second = team.publish(peer, self.folder, ["One"], "Sam", exchange="pilot", signing_key=key)
        trust = self.root / "trust.yaml"
        trust.write_text(
            json.dumps(
                dict(
                    version=1,
                    exchange="pilot",
                    publishers={
                        first["source"]: dict(
                            owner="Sam", projects=["One"], public_key=public, minimum_revision=1
                        )
                    },
                )
            )
        )
        flags = ("--team-folder", str(self.folder), "--team-trust", str(trust))
        with (
            patch("dailies.cli.time.time", return_value=self.now),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(cli.main(["team-checkpoint", *flags]), 0)
        self.assertIn("Recorded 1", output.getvalue())
        self.assertEqual(self.read("A", *flags)["needs"][0]["reporters"], ["Sam"])
        Path(second["file"]).unlink()
        self.assertEqual(self.read("A", *flags)["needs"][0]["state"], "Team evidence unavailable")

    def test_grouped_aliases_keep_dispute_ahead_of_stale_reports(self):
        other = "https://jira.example.org/browse/API-43"
        self.add("A", REF)
        self.add("A", other)
        self.add("A", "local:B")
        self.local.write("B", "link", "Riley", refs=[REF, other])
        record = {"status": "planning", "done": 0, "total": 0, "key": "Peer"}
        stale = {"source": "one", "owner": "Sam", "published": self.now - team.STALE - 1}
        fresh = {"source": "two", "owner": "Lee", "published": self.now}
        stale["issues"] = [dict(record, refs=[other])]
        fresh["issues"] = [dict(record, refs=[REF], status="ready")]
        (node,) = dependencies.read(self.local.db, "A", self.now, [stale, fresh])["needs"]
        self.assertEqual(node["state"], "Disputed")
        self.assertEqual(len(node["requirements"]), 3)

    def test_ambiguous_team_report_keeps_local_identity_and_cycle(self):
        self.add("A", REF)
        peer = self.make(self.root / "peer.db", "Peer", [REF, "demo/other#2"])
        team.publish(peer, self.folder, ["One"], "Sam")
        args = ("--team-folder", str(self.folder))
        self.assertEqual(self.read("A", *args)["needs"][0]["state"], "Ambiguous")
        self.add("B", "local:A")
        self.local.write("B", "link", "Riley", refs=[REF])
        (node,) = self.read("A", *args)["needs"]
        self.assertEqual(node["state"], "Cycle")
        self.assertEqual(node["local"], "B")
        self.assertEqual(node["ambiguous_refs"], [REF])
        self.assertNotIn("ambiguous_refs", self.read()["needs"][0])
        self.assertIn("Ambiguous team report", self.show("A", *args))

    def test_ambiguous_team_report_does_not_split_grouped_conditions(self):
        self.add("A", "local:B")
        self.add("A", REF)
        self.local.write("B", "link", "Riley", refs=[REF])
        peer = self.make(self.root / "peer.db", "Peer", [REF, "demo/other#2"])
        team.publish(peer, self.folder, ["One"], "Sam")
        (node,) = self.read("A", "--team-folder", str(self.folder))["needs"]
        self.assertEqual(node["local"], "B")
        self.assertEqual(node["ambiguous_refs"], [REF])
        self.assertEqual(node["state"], self.read()["needs"][0]["state"])
        self.assertEqual(len(node["requirements"]), 2)

    def test_invalid_changes(self):
        seq = self.local.latest_sequence()
        for args in [
            ("--condition", "X"),
            ("--add", "local:B"),
            ("--offset", "-1"),
            ("--remove", "demo/test#5"),
            ("--add", "local:B", "--team-folder", "x"),
            ("--add", "local:", "--condition", "X"),
        ]:
            with self.assertRaises(Error):
                self.show("A", *args)
        for ref in ["ABC-123", "local:missing", "local:A"]:
            with self.assertRaises(Error):
                self.add("A", ref)
        self.assertEqual(self.local.latest_sequence(), seq)

    def test_team_arrival_and_removal(self):
        self.add("A", REF)
        reader = team.Folder(self.folder)

        def view(tag=None):
            status, token, result = web.view(
                self.path, "view=work&key=A&dependencies=0", tag, True, shared=reader, sample_time=self.now
            )
            self.assertEqual(status, 200)
            return token, result["issue"]["hierarchy"]["dependencies"]["needs"][0]["state"]

        token, state = view()
        self.assertEqual(state, "Unresolved")
        peer = self.make(self.root / "other.db", "Z", [REF])
        peer.write(
            "OTHER",
            "plan",
            "Sam",
            title="Same title",
            refs=["https://jira.other.org/browse/API-42"],
            project="One",
        )
        report = Path(team.publish(peer, self.folder, ["One"], "Sam")["file"])
        token, state = view(token)
        self.assertEqual(state, "Reported · ready · 0/1 tasks")
        self.assertIn("Sam", self.show("A", "--team-folder", str(self.folder)))
        node = self.read("A", "--team-folder", str(self.folder))["needs"][0]
        self.assertEqual(node["reports"], 1)
        self.assertEqual(node["published"], self.now)
        self.now += team.STALE + 1
        token, state = view(token)
        self.assertEqual(state, "Stale")
        report.unlink()
        _, state = view(token)
        self.assertEqual(state, "Team evidence unavailable")
        self.assertEqual(self.read()["needs"][0]["state"], "Unresolved")

    def test_disputed_and_matching_evidence(self):
        self.add("A", REF)
        sources = []
        for n in (1, 2):
            peer = self.make(self.root / f"{n}.db", "Z", [REF])
            sources.append(peer)
            team.publish(peer, self.folder, ["One"], str(n))

        def state():
            docs, warnings = team.Folder(self.folder).read(self.now)
            return dependencies.read(self.local.db, "A", self.now, docs, warnings)["needs"][0]["state"]

        self.assertEqual(state(), "Reported · ready · 0/1 tasks")
        self.local.write("B", "link", "Riley", refs=[REF])
        self.assertEqual(state(), "Disputed")
        self.local.write("B", "add", "Riley", name="Step")
        self.assertEqual(state(), "Local · ready")
        peer.write("Z", "done", "Riley", id=1)
        team.publish(peer, self.folder, ["One"], "2")
        self.assertEqual(state(), "Disputed")
        peer.write("Z", "link", "Riley", refs=["demo/test#9"])
        team.publish(peer, self.folder, ["One"], "2")
        (node,) = self.read("A", "--team-folder", str(self.folder))["needs"]
        self.assertEqual(node["state"], "Local · ready")
        self.assertEqual(node["local"], "B")
        self.assertEqual(node["ambiguous_refs"], [REF])

    def test_cross_project_diamond_matches_web(self):
        self.add("B", "local:A")
        self.local.write("C", "plan", "Riley", title="Mobile", project="Three")
        self.add("C", "local:A")
        self.local.write("D", "plan", "Riley", title="Release", project="Four")
        self.show("D", "--add", "local:C", "--condition", "Check mobile")
        self.add("D", "demo/test#4")
        self.local.write("E", "plan", "Riley", title="Review")
        self.add("E", "local:D")
        self.add("E", "local:A")
        revision = self.local.latest_sequence()
        data = self.read("A")
        self.assertEqual(data["blocks"], ["B", "C", "E"])
        self.assertEqual(data["count"], 3)
        impact = data["impact"]
        self.assertEqual([impact[k] for k in ("total", "direct", "indirect")], [4, 3, 1])
        self.assertEqual(
            [(r["key"], r["distance"], r["via"]) for r in impact["items"]],
            [("B", 1, "A"), ("C", 1, "A"), ("E", 1, "A"), ("D", 2, "B")],
        )
        self.assertIn("D · Release · Four · 2 links via B · No tasks planned", self.show("A"))
        self.assertEqual(impact["items"][-1]["conditions"], ["Confirm contract"])
        self.assertNotIn("Check mobile", self.show("A"))
        query = "view=work&key=A&dependencies=0"
        _, tag, payload = web.view(self.path, query, None, False)
        self.assertEqual(payload["issue"]["hierarchy"]["dependencies"], data)
        self.assertEqual(self.local.latest_sequence(), revision)
        self.assertEqual(self.read("A", "--offset", "100")["impact"]["items"], [])
        self.show("D", "--remove", "demo/test#4")
        status, _, updated = web.view(self.path, query, tag, False)
        self.assertEqual(status, 200)
        rerouted = updated["issue"]["hierarchy"]["dependencies"]["impact"]["items"][-1]
        self.assertEqual((rerouted["via"], rerouted["conditions"]), ("C", ["Check mobile"]))
        self.assertEqual(hierarchy.read(self.local, "A")["total"], 1)

    def test_separate_cycles_in_impact(self):
        self.add("B", "local:A")
        self.add("B", REF)
        self.local.write("C", "plan", "Riley", title="Mobile", project="Three")
        self.add("C", "local:B")
        self.local.write("D", "plan", "Riley", title="Release")
        self.add("D", "local:C")
        self.local.write("C", "link", "Riley", refs=[REF])
        query = "key=A&dependencies=0"
        revision = self.local.latest_sequence()
        data = self.read()
        self.assertEqual(data["cyclic"], [])
        impact = data["impact"]
        self.assertEqual(impact["cycle_members"], 2)
        self.assertEqual(impact["first_cycle_offset"], 0)
        self.assertEqual(
            [(r["key"], r["cycle"], r["cycle_via"]) for r in impact["items"]],
            [("B", False, "C"), ("C", False, "B"), ("D", False, None)],
        )
        self.assertIn("Separate cycle via C", self.show("A"))
        self.assertIn("Cycle with selected issue via B", self.show("B"))
        self.assertEqual(self.read("B")["cyclic"], ["C"])
        _, tag, response = web.view(self.path, query, None, False)
        self.assertEqual(response["issue"]["hierarchy"]["dependencies"], data)
        self.assertEqual(self.local.latest_sequence(), revision)
        self.local.write("E", "plan", "Riley", title="Other", refs=[REF])
        status, _, response = web.view(self.path, query, tag, False)
        self.assertEqual(status, 200)
        cleared = response["issue"]["hierarchy"]["dependencies"]["impact"]
        self.assertEqual(cleared["cycle_members"], 0)
        self.assertIsNone(cleared["first_cycle_offset"])
        self.assertTrue(all(r["cycle_via"] is None for r in cleared["items"]))

    def test_independent_loops_and_self_reference(self):
        forward = {"A": {"B"}, "B": {"A"}, "C": {"A", "C", "D"}, "D": {"C"}, "E": {"D"}}
        reverse = {k: {v for v in forward if k in forward[v]} for k in forward}
        links, shared = dependencies.cycle_links("A", forward, reverse)
        self.assertEqual(shared, {"A", "B"})
        self.assertEqual(links, {"A": "B", "B": "A", "C": "D", "D": "C"})

    def test_cycle_links_match_mutual_reachability(self):
        # Enumerate all directed graphs on three vertices, including self-references.
        keys = "ABC"
        for mask in range(512):
            graph = {k: set() for k in keys}
            reverse = {k: set() for k in keys}
            for i, k in enumerate(keys):
                for j, need in enumerate(keys):
                    if mask & (1 << (3 * i + j)):
                        graph[k].add(need)
                        reverse[need].add(k)
            selected = dependencies.reachable(reverse, "A")
            expected = {}
            for k in selected:
                choices = [v for v in graph[k] if k in dependencies.reachable(graph, v)]
                if choices:
                    expected[k] = min(choices, key=lambda v: (v == k, v))
            links, shared = dependencies.cycle_links("A", graph, reverse)
            self.assertEqual(links, expected, mask)
            self.assertEqual(shared, selected & dependencies.reachable(graph, "A"), mask)

    def test_late_cycles_and_ambiguous_paths(self):
        self.add("A", REF)
        self.add("B", "local:A")
        self.local.write("B", "link", "Riley", refs=[REF])
        self.assertTrue(self.read()["impact"]["items"][0]["cycle"])
        self.assertIn("Cycle", self.show("A"))
        self.assertEqual(self.read()["impact"]["total"], 1)
        self.local.write("C", "plan", "Riley", title="Ambiguous", refs=[REF])
        self.assertFalse(self.read()["impact"]["items"][0]["cycle"])
        self.assertEqual(self.read("B")["impact"]["total"], 0)
        self.add("C", "demo/test#45")
        self.local.write("C", "link", "Riley", refs=["demo/test#45"])
        graph = self.read("C")
        self.assertEqual(graph["needs"][0]["state"], "Cycle")
        self.assertEqual(graph["blocks"], [])
        self.assertEqual(graph["impact"]["total"], 0)

    def test_indirect_paging(self):
        self.add("B", "local:A")
        for n in range(25):
            key = f"Leaf-{n:02}"
            self.local.write(key, "plan", "Riley", title=key)
            self.add(key, "local:B")
        self.local.write("Leaf-24", "add", "Riley", name="Test the new client")
        self.show("Leaf-24", "--set-tasks", "local:B", "--task", "1")
        self.assertNotIn("Test the new client", self.show("A"))
        self.assertIn("Test the new client", self.show("A", "--offset", "24"))
        self.add("Leaf-24", REF)
        self.local.write("Leaf-24", "link", "Riley", refs=[REF])
        self.assertEqual(self.read()["impact"]["first_cycle_offset"], 24)
        self.assertIn("--offset 24", self.show("A"))
        self.assertIn("Self-reference", self.show("A", "--offset", "24"))
        page = self.read("A", "--offset", "24")
        self.assertEqual(page["blocks"], [])
        self.assertEqual([r["key"] for r in page["impact"]["items"]], ["Leaf-23", "Leaf-24"])
        self.assertEqual(page["impact"]["total"], 26)
        self.assertEqual(
            web.view(self.path, "key=A&dependencies=24", None, False)[2]["issue"]["hierarchy"][
                "dependencies"
            ],
            page,
        )
        self.assertNotIn("dependencies", web.view(self.path, "key=A", None, False)[2]["issue"]["hierarchy"])

    def test_many_blocked_and_stale_local(self):
        self.local.write("A", "start", "Riley", id=1)
        for n in range(25):
            key = f"P-{n:02}"
            self.local.write(key, "plan", "Riley", title=key)
            self.add(key, "local:A")
        self.assertIn("--offset 24", self.show("A"))
        self.assertEqual(self.read("A", "--offset", "24")["blocks"], ["P-24"])
        graph = dependencies.read(self.local.db, "P-00", self.now + IDLE + 1)
        self.assertEqual(graph["needs"][0]["state"], "Local · stale")
        self.assertEqual(len(dependencies.reachable({i: {i + 1} for i in range(10000)}, 0)), 10001)
