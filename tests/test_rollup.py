"""The CLI and web watchlists count the same leaves, including partial estimates."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, rollup, web
from dailies.storage import Store
from dailies.tracker import Error


class Rollups(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "case.db"
        self.enterContext(
            patch.dict(
                os.environ, DAILIES_DB=str(self.path), HOME=str(self.path.parent), DAILIES_SESSION=""
            )
        )
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        for key in "ABCDE":
            self.store.write(
                key, "plan", "Riley", title=f"Issue {key}", project="One" if key == "A" else "Two", now=100
            )
            for num in range(1, 5):
                start = 100 + 100 * num
                self.store.write(key, "add", "Riley", name=f"Task {num}", now=start)
                if num < 4:
                    self.store.write(key, "start", "Riley", id=num, now=start + 1)
                    self.store.write(key, "done", "Riley", id=num, now=start + 61)

    def test_delivery_evidence(self):
        for key in "ABC":
            self.store.write(key, "done", "Riley", id=4, now=600)
        self.assertIn("Delivery unknown", self.run_cli("C"))
        self.assertIn("No issues in scope", self.run_cli("MISSING"))
        for key in "AB":
            self.store.write(key, "stages", "Riley", names=["Deploy"], now=610)
        self.store.write("A", "stage", "Riley", name="Deploy", detail="Confirmed", now=620)
        self.assertIn("1 of 3 delivered · 1 pending · 1 unknown", self.run_cli("A", "B", "C", "C"))
        self.store.write("A", "stage", "Riley", name="Deploy", detail="Retry", reopen=True, now=630)
        group = json.loads(self.run_cli("A", "B", "C", "--json"))
        self.assertEqual(
            (group["done"], group["delivered"], group["pending_delivery"], group["without_stages"]),
            (12, 0, 2, 1),
        )

    def run_cli(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(["rollup", *args])
        return out.getvalue()

    def scoped(self, key, ref, *ids):
        self.store.write(
            key, "depends", "Riley", add=ref, condition="Private requirement", tasks=list(ids), now=510
        )

    @patch.dict(os.environ, DAILIES_USER="Sam")
    def test_overlap_on_both_watch_surfaces(self):
        for i, key in enumerate("ABB"):
            self.store.write(key, "add", "Riley", name=f"Private title {i}", now=505)
        self.scoped("B", "local:A", 4)
        self.save({"issues": ["A", "B"]})
        with patch("dailies.storage.time.time", return_value=600):
            group = json.loads(self.run_cli("A", "B", "A", "--json"))
            self.assertEqual(group["order"]["seconds"], [180] * 3)
            self.assertEqual(group["serial"], [300] * 3)
            self.assertEqual(group["parallel"], [180] * 3)
            self.assertEqual(
                group["order"]["after"],
                [dict(key="B", needs=["A"], groups=[dict(tasks=2, needs=[]), dict(tasks=1, needs=["A"])])],
            )
            self.assertNotIn("Private", str(group))
            text = self.run_cli("A", "B")
            self.assertIn("B · 2 tasks can overlap", text)
            self.assertIn("B · 1 task after A", text)
            self.assertEqual(
                web.view(self.path, "view=briefing&watch=A&watch=B", None, False)[2]["briefing"]["watch"],
                group,
            )
            saved = json.loads(self.run_cli("--dashboard", "shift", "--json"))
            self.assertEqual(saved, web.view(self.path, "view=views&id=shift&remaining=1", None, False)[2])
            self.assertEqual(saved["order"], group["order"])
        self.store.write("B", "start", "Riley", id=4, now=520)
        self.assertEqual(rollup.watch(self.store, "AB", 550)["order"]["seconds"], [150] * 3)
        self.store.write("B", "done", "Riley", id=4, now=580)
        self.assertIsNone(rollup.watch(self.store, "B", 600)["order"])
        self.store.write("B", "reopen", "Riley", id=4, detail="Retry", now=590)
        self.assertIn("Outside watchlist", self.run_cli("B"))
        self.store.write("B", "wait", "Riley", id=4, detail="Waiting", now=595)
        self.assertIsNone(rollup.watch(self.store, "AB", 600)["order"]["seconds"])
        self.assertIn("B · 2 tasks with no prerequisite", self.run_cli("A", "B"))

    def test_release_times_and_shared_tasks(self):
        for i, key in enumerate("BBCC"):
            self.store.write(key, "add", "Riley", name=f"Extra {i}", now=505)
        self.scoped("C", "local:A", 4, 6)
        self.scoped("C", "demo/portal#25", 5, 6)
        self.store.write("B", "link", "Riley", refs=["demo/portal#25"], now=511)
        self.need("D", "local:C")
        # A ends at minute 1. C works one minute, waits until minute 3 for B,
        # then does two tasks. D follows at minute 5.
        order = rollup.watch(self.store, "ABCD", 600)["order"]
        self.assertEqual(order["seconds"], [360] * 3)
        self.assertEqual(
            order["after"][0]["groups"],
            [dict(tasks=1, needs=["A"]), dict(tasks=1, needs=["A", "B"]), dict(tasks=1, needs=["B"])],
        )
        self.need("C", "local:E")
        order = rollup.watch(self.store, "ABCDE", 600)["order"]
        self.assertTrue(all("E" in g["needs"] for g in order["after"][0]["groups"]))
        self.assertEqual(order["seconds"], [360] * 3)

    def test_alias_coalescing_and_invalid_scopes(self):
        self.store.write("B", "add", "Riley", name="Extra", now=505)
        self.scoped("B", "demo/app#9", 4)
        self.scoped("B", "local:A", 5)
        self.store.write("A", "link", "Riley", refs=["demo/app#9"], now=520)
        order = rollup.watch(self.store, "AB", 600)["order"]
        self.assertEqual(order["after"], [dict(key="B", needs=["A"])])
        self.assertEqual(order["seconds"], [180] * 3)
        self.store.write("B", "drop", "Riley", id=4, detail="Removed", now=525)
        order = rollup.watch(self.store, "AB", 600)["order"]
        self.assertIsNone(order["seconds"])
        self.assertEqual(order["problems"], {"B": "Review dependency task selection"})
        self.store.write("B", "depends", "Riley", remove="demo/app#9", now=530)
        self.store.write("B", "add", "Riley", name="Child", parent=5, now=535)
        self.assertIn("Review dependency task selection", self.run_cli("A", "B"))

    def test_invalid_selection_preserves_other_links_and_cycles(self):
        self.store.write("B", "add", "Riley", name="Extra", now=505)
        self.scoped("B", "local:C", 4)
        self.scoped("B", "local:A", 5)
        self.need("B", "local:E")
        self.need("A", "demo/app#9")
        self.store.write("B", "link", "Riley", refs=["demo/app#9"])
        self.store.write("B", "drop", "Riley", id=4, detail="Removed")
        order = json.loads(self.run_cli("A", "B", "C", "--json"))["order"]
        self.assertIsNone(order["seconds"])
        self.assertEqual(order["impact"]["cycles"], ["A", "B"])
        self.assertEqual(
            order["problems"]["B"],
            "Dependency cycle · Outside watchlist · Review dependency task selection",
        )
        url = "view=briefing&watch=A&watch=B&watch=C"
        self.assertEqual(web.view(self.path, url, None, False)[2]["briefing"]["watch"]["order"], order)

    def test_many(self):
        self.assertIn("75%", self.run_cli(*"ABCDE"))
        d = json.loads(self.run_cli(*"ABCDEA", "--json"))
        self.assertEqual((d["done"], d["total"], d["issues"]), (15, 20, 5))
        self.assertEqual(d["serial"], [300] * 3)
        self.assertEqual(d["parallel"], [60] * 3)
        url = "view=briefing&project=One" + "".join("&watch=" + k for k in "ABCDEA")
        brief = web.view(self.path, url, None, False)[2]["briefing"]
        self.assertEqual(brief["watch"], d)
        self.assertEqual(brief["overall"]["total"], 4)
        with self.assertRaisesRegex(Error, "25"):
            rollup.watch(self.store, range(26), 1000)

    def test_incomplete(self):
        self.store.write("Z", "plan", "Riley", title="Unplanned")
        self.store.write("A", "wait", "Riley", id=4, detail="Approval")
        self.assertIn("Missing issue", self.run_cli("A", "B", "missing"))
        for key in ("A", "Z", "missing"):
            group = json.loads(self.run_cli(key, "B", "--json"))
            self.assertIsNone(group["serial"])
            self.assertEqual(group["estimated"], 1)
        self.assertIn("No combined forecast", self.run_cli("Z"))
        self.assertIn("Resolve the blocker", self.run_cli("A"))
        self.store.write("B", "done", "Riley", id=4)
        self.assertIn("All planned tasks complete", self.run_cli("B"))
        self.store.write("Z", "add", "Riley", name="First")
        self.assertIn("three timed completions", self.run_cli("Z"))

    def need(self, key, target):
        self.store.write(key, "depends", "Riley", add=target, condition="Private acceptance details")

    def test_impact_counts_diamonds_once(self):
        for issue, needs in (("C", "A"), ("B", "A"), ("D", "B"), ("D", "C")):
            self.need(issue, "local:" + needs)
        expected = dict(
            cycles=[],
            ranking=[
                dict(key="A", direct=["B", "C"], affected=["B", "C", "D"]),
                dict(key="B", direct=["D"], affected=["D"]),
                dict(key="C", direct=["D"], affected=["D"]),
            ],
        )
        for keys in ("ABCDE", "EDCBA"):
            self.assertEqual(json.loads(self.run_cli(*keys, "--json"))["order"]["impact"], expected)
        self.assertIn("A · 3 affected · 2 direct · 1 indirect", self.run_cli(*"ABCD"))
        self.save({"projects": ["One", "Two"]})
        self.assertEqual(
            json.loads(self.run_cli("--dashboard", "shift", "--user", "Sam", "--json"))["order"]["impact"],
            expected,
        )

    def test_cycle_keeps_other_problems_visible(self):
        self.need("A", "demo/app#1")
        self.need("A", "local:E")
        self.need("A", "demo/app#2")
        self.need("A", "demo/app#3")
        self.need("B", "local:A")
        self.store.write("B", "link", "Riley", refs=["demo/app#1"])
        group = json.loads(self.run_cli("A", "B", "--json"))
        problems = group["order"]["problems"]
        self.assertEqual(problems["A"], "Dependency cycle · Outside watchlist · Unresolved")
        self.assertEqual(problems["B"], "Dependency cycle")
        self.assertIn(problems["A"], self.run_cli("A", "B"))
        url = "view=briefing&watch=A&watch=B"
        self.assertEqual(web.view(self.path, url, None, False)[2]["briefing"]["watch"], group)

    def test_all_cycles(self):
        for first, second in (("A", "B"), ("C", "D")):
            ref = f"demo/item#{ord(first)}"
            self.need(first, ref)
            self.need(second, "local:" + first)
            self.store.write(second, "link", "Riley", refs=[ref])
        self.need("E", "local:A")
        order = json.loads(self.run_cli(*"ABCDE", "--json"))["order"]
        self.assertEqual(order["impact"]["cycles"], list("ABCD"))
        self.assertEqual(
            order["impact"]["ranking"][0], dict(key="A", direct=["B", "E"], affected=["B", "E"])
        )
        self.assertEqual(order["first"], [])
        self.assertIn("Review dependency cycles · A, B, C, D", self.run_cli(*"ABCDE"))

    def test_parallel_paths_and_join(self):
        self.need("C", "local:A")
        self.need("C", "local:B")
        self.need("D", "local:C")
        self.need("E", "local:B")
        for n in range(4):
            self.store.write("E", "add", "Riley", name=f"Another task {n}")
        with patch("dailies.dependencies.index", side_effect=AssertionError):
            group = json.loads(self.run_cli(*"EDCBAB", "--json"))
        order = group["order"]
        self.assertEqual(order["first"], ["A", "B"])
        steps = json.loads(json.dumps(order, sort_keys=True))["after"]
        self.assertEqual(
            {step["key"]: step["needs"] for step in steps}, {"C": ["A", "B"], "D": ["C"], "E": ["B"]}
        )
        sequence = [step["key"] for step in steps]
        self.assertLess(sequence.index("C"), sequence.index("D"))
        # E can run while C and D run. A shared prerequisite counts only once.
        self.assertEqual(order["seconds"], [360] * 3)
        self.assertEqual(group["serial"], [540] * 3)
        self.assertEqual(group["parallel"], [300] * 3)
        self.assertNotIn("Private acceptance", str(group))
        text = self.run_cli(*"ABCDE")
        self.assertIn("With dependencies", text)
        self.assertIn("C after A, B", text)
        self.assertLess(text.index("With dependencies"), text.index("Ignoring dependencies"))
        url = "view=briefing&project=One" + "".join("&watch=" + k for k in "EDCBA")
        self.assertEqual(web.view(self.path, url, None, False)[2]["briefing"]["watch"], group)
        self.store.write("B", "wait", "Riley", id=4, detail="Blocked")
        self.assertIsNone(json.loads(self.run_cli(*"ABCDE", "--json"))["order"]["seconds"])
        self.assertIn("C after A, B", self.run_cli(*"ABCDE"))

    def test_unresolved_outside_alias_cycle_and_retry(self):
        self.store.write("Z", "plan", "Riley", title="Unplanned")
        self.need("E", "local:Z")
        self.assertIn("E · Unplanned prerequisite", self.run_cli("E", "Z"))
        self.need("A", "demo/app#42")
        self.need("B", "local:A")
        self.assertIn("A · Unresolved", self.run_cli("A", "B"))
        self.store.write("B", "link", "Riley", refs=["demo/app#42"])
        self.assertIn("A · Outside watchlist", self.run_cli("A"))
        self.assertIn("Dependency cycle", self.run_cli("B", "A"))
        self.store.write("C", "link", "Riley", refs=["demo/app#42"])
        self.assertIn("A · Ambiguous", self.run_cli("A", "B", "C"))
        self.store.write("A", "depends", "Riley", remove="demo/app#42")
        self.need("A", "demo/app#5")
        self.need("A", "local:C")
        self.store.write("C", "link", "Riley", refs=["demo/app#5"])
        order = json.loads(self.run_cli("A", "B", "C", "--json"))["order"]
        self.assertEqual(order["after"][0]["needs"], ["C"])
        self.assertEqual(order["seconds"], [180] * 3)
        self.store.write("C", "done", "Riley", id=4)
        self.assertEqual(json.loads(self.run_cli("A", "B", "C", "--json"))["order"]["seconds"], [120] * 3)
        self.store.write("A", "done", "Riley", id=4)
        self.assertIsNone(json.loads(self.run_cli("A", "C", "--json"))["order"])

    def test_qualified_links_share_one_lookup_and_each_bound_uses_its_own_path(self):
        self.store.write("A", "link", "Riley", refs=["demo/app#7"])
        self.store.write("B", "link", "Riley", refs=["demo/app#8"])
        self.need("C", "demo/app#7")
        self.need("C", "demo/app#8")
        with patch("dailies.dependencies.index", wraps=rollup.dependencies.index) as lookup:
            group = rollup.watch(self.store, "CBA", 600)
        lookup.assert_called_once()
        self.assertEqual(group["order"]["after"], [{"key": "C", "needs": ["A", "B"]}])
        estimates = {"A": [10, 20, 90], "B": [15, 35, 50], "C": [5, 10, 20]}
        with patch(
            "dailies.rollup.task_eta", side_effect=lambda feature, now: ("", estimates[feature.key])
        ):
            group = rollup.watch(self.store, "CBA", 600)
        self.assertEqual(group["order"]["seconds"], [20, 45, 110])

    def save(self, scope, base=0):
        from dailies import dashboards

        doc = dict(version=1, title="My work", scope=scope, order="recent", widgets=["progress"])
        dashboards.change(self.store.db, "Sam", 600, dict(op="save", id="shift", base=base, definition=doc))

    @patch.dict(os.environ, DAILIES_USER="Sam")
    def test_saved_revision_scope_and_pin(self):
        from dailies import dashboards

        self.need("C", "local:A")
        self.save({"issues": ["A", "C"]})
        self.save({"projects": ["One"]}, 1)
        dashboards.change(self.store.db, "Sam", 601, dict(op="pin", id="shift", base=2, revision=1))
        args = ["--dashboard", "shift"]
        url = "view=views&id=shift&remaining=1"
        with patch("dailies.storage.time.time", return_value=1000):
            saved = json.loads(self.run_cli(*args, "--json"))
            self.assertEqual(saved, web.view(self.path, url, None, False)[2])
            self.assertIn("shift · layout v1", self.run_cli(*args))
            self.assertEqual(saved["order"]["seconds"], [120] * 3)
            self.assertEqual(saved["dashboard"], dict(id="shift", revision=1, captured=1000))
            self.assertNotIn("Private acceptance", str(saved))
            other = json.loads(self.run_cli(*args, "--revision", "2", "--json"))
            self.assertEqual(other, web.view(self.path, url + "&revision=2", None, False)[2])
            self.assertEqual([i["key"] for i in other["members"]], ["A"])
            self.store.write("A", "done", "Riley", id=4, now=800)
            self.assertEqual(json.loads(self.run_cli(*args, "--json"))["done"], 7)
        with self.assertRaisesRegex(Error, "unavailable"):
            self.run_cli(*args, "--user", "Another")
        with self.assertRaisesRegex(Error, "revision unavailable"):
            self.run_cli(*args, "--revision", "3")
        with self.assertRaisesRegex(Error, "positive revision"):
            self.run_cli(*args, "--revision", "0")
        with self.assertRaisesRegex(Error, "Local dashboards unavailable"):
            web.view(self.path, url, None, True)
        for mixed in (["A", *args], ["A", "--revision", "1"], ["A", "--user", "Sam"], []):
            with self.assertRaisesRegex(Error, "dashboard"):
                self.run_cli(*mixed)

    @patch.dict(os.environ, DAILIES_USER="Sam")
    def test_saved_limits_and_missing_selectors(self):
        self.save({"issues": ["A", "MISSING"]})
        args = ["--dashboard", "shift"]
        group = json.loads(self.run_cli(*args, "--json"))
        self.assertEqual(group["missing"], ["MISSING"])
        self.assertIsNone(group["serial"])
        self.save({"projects": ["One", "Missing"]}, 1)
        with self.assertRaisesRegex(Error, "unmatched"):
            self.run_cli(*args)
        url = "view=views&id=shift&remaining=1"
        status, _, error = web.view(self.path, url, None, False)
        self.assertEqual(status, 400)
        self.assertIn("unmatched", error["error"])
        for invalid in ("abc", "0", "-1", "9223372036854775808"):
            status, _, error = web.view(self.path, url + "&revision=" + invalid, None, False)
            self.assertEqual(status, 400)
            self.assertIn("positive revision", error["error"])
        self.save({"projects": ["One", "Two"]}, 2)
        for n in range(20):
            self.store.write(f"X-{n}", "plan", "Sam", title="New", project="Two")
        self.assertEqual(json.loads(self.run_cli(*args, "--json"))["issues"], 25)
        self.store.write("EXTRA", "plan", "Sam", title="Extra", project="One")
        with patch("dailies.rollup.watch", side_effect=AssertionError):
            with self.assertRaisesRegex(Error, "25"):
                self.run_cli(*args)
            status, _, error = web.view(self.path, url, None, False)
            self.assertEqual(status, 400)
            self.assertIn("25", error["error"])
