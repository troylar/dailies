"""Check shared-folder publication and read-only views with independent databases."""

import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, team, team_view, web
from dailies.storage import Store
from dailies.tracker import Error

NOW = 1780000000
REF = "https://github.com/demo/portal/issues/5"


class TeamTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.path = self.base / "Shared"
        self.path.mkdir()
        self.reader = team.Folder(self.path)
        self.a = self.tracker("A")
        self.b = self.tracker("B")

    def tracker(self, name):
        store = Store(self.base / name, clock=lambda: NOW)
        self.addCleanup(store.db.close)
        for key, refs in (
            ("F", ["dailies:checkout"]),
            ("X", ["Demo/Portal#5" if name == "A" else REF]),
            ("Y", ["LOCAL-1"]),
        ):
            store.write(key, "plan", name, title=key, project="Portal", refs=refs)
        store.write("X", "parent", name, parent="F")
        store.write("X", "add", name, name="Finish")
        store.write("Y", "add", name, name="Review")
        store.write("Y", "start", name, id=1)
        store.write("X", "note", name, detail="private journal")
        store.write("SECRET", "plan", name, title="unshared", project="Other")
        store.write("Y", "parent", name, parent="SECRET")
        return store

    def share(self, store=None, owner="Riley"):
        return Path(team.publish(store or self.a, self.path, ["Portal"], owner)["file"])

    def board(self, **params):
        return team_view.dashboard(*self.reader.read(NOW), NOW, params)

    def test_matching_and_counts_on_two_independent_readers(self):
        first = self.share()
        before = self.a.latest_sequence()
        self.share(self.b, "Sam")
        raw = first.read_text()
        for value in ("private journal", "SECRET", "Other", "LOCAL-1", "unshared"):
            self.assertNotIn(value, raw)
        self.assertIn("Review", raw)
        one = self.board()
        other = team_view.dashboard(*team.Folder(self.path).read(NOW), NOW, {})
        self.assertEqual(one, other)
        self.assertEqual(one["count"], 4)
        self.assertEqual(one["totals"], dict(done=0, total=3, blocked=0, disputed=0))
        self.assertEqual(one["unassigned"], 2)
        child = next(row for row in one["items"] if row["id"] == REF)
        self.assertEqual({r["owner"] for r in child["records"]}, {"Riley", "Sam"})
        self.assertEqual(child["depth"], 1)
        self.assertEqual(self.board(person="Sam")["count"], 3)
        self.assertEqual(self.board(project="Other")["count"], 0)
        self.assertEqual(self.board(q="portal/issues")["count"], 1)
        self.assertTrue(self.board(q="portal/issues")["items"][0]["context"])
        self.assertEqual(self.a.latest_sequence(), before)
        self.a.write("X", "done", "Riley", id=1)
        self.share()
        info = self.board()
        self.assertEqual(info["totals"]["disputed"], 1)
        self.assertEqual(info["totals"]["total"], 2)
        shared = next(row for row in info["items"] if row["id"] == REF)
        self.assertEqual(shared["problems"], ["Progress differs", "Status differs"])
        self.assertTrue(
            team_view.dashboard(*self.reader.read(NOW), NOW + team.STALE + 1, {})["sources"][0]["stale"]
        )

    def test_publication_preserves_evidence_time_without_exposing_pr_details(self):
        self.a.write("X", "pr", "Riley", ref="private/repo#3", status="draft", title="Internal details")
        self.a.clock = lambda: NOW + 7200
        doc = team.read_file(self.share())
        row = next(r for r in doc["issues"] if r["key"] == "X")
        self.assertEqual(row["pr_updated"], NOW)
        self.assertEqual(doc["published"], NOW + 7200)
        self.assertIsNone(row["review_updated"])
        self.assertNotIn("Internal details", str(doc))
        self.assertNotIn("private/repo", str(doc))
        local = self.a.read("X")
        local.prs["private/repo#3"]["checks"] = {"tests": {"at": NOW + 60, "detail": "private"}}
        from dailies.reports import overview

        summary = team.summary(overview(local, NOW + 7200), {})
        self.assertEqual(summary["review_updated"], NOW + 60)
        self.assertNotIn("private", str(summary))

    def test_partial_duplicate_delayed_and_conflicting_publications(self):
        first = self.share()
        second = self.share()
        self.assertEqual(self.board()["sources"][0]["revision"], 2)
        copy = second.with_name(second.stem + " (copy).json")
        shutil.copyfile(second, copy)
        self.assertEqual(len(self.board()["sources"]), 1)
        second.write_text("{")
        copy.unlink()
        board = self.board()
        self.assertEqual(board["sources"][0]["revision"], 2)
        self.assertEqual(len(board["warnings"]), 2)
        cold = team.Folder(self.path).read(NOW)
        self.assertEqual(cold[0][0]["revision"], 1)
        first.unlink()
        self.assertIn("Missing snapshot", self.board()["warnings"][-1])
        self.share()
        self.assertFalse(any("Delayed" in w for w in self.board()["warnings"]))
        self.share()
        bundle = json.loads(second.read_text())
        bundle["snapshot"]["owner"] = "Other"
        copy.write_bytes(team.encoded(bundle))
        self.assertIn("invalid snapshot", self.board()["warnings"][0])
        bundle["sha256"] = team.digest(bundle["snapshot"])
        copy.write_bytes(team.encoded(bundle))
        result = self.board()
        self.assertIn("Conflicting", result["warnings"][0])
        self.assertEqual(result["sources"][0]["revision"], 3)
        self.assertEqual(len(self.board()["sources"]), 1)
        self.path.rename(self.base / "moved")
        self.assertIn("unavailable", self.board()["warnings"][0])

    def test_conflicts_with_and_without_an_earlier_verified_report(self):
        first = self.share()
        self.assertEqual(self.board()["count"], 3)
        newer = self.share()
        bundle = json.loads(newer.read_text())
        bundle["snapshot"]["owner"] = "Someone else"
        bundle["sha256"] = team.digest(bundle["snapshot"])
        newer.with_name(newer.stem + "-duplicate.json").write_bytes(team.encoded(bundle))
        self.assertEqual(self.board()["sources"][0]["revision"], 1)
        first.unlink()
        empty, warnings = team.Folder(self.path).read(NOW)
        self.assertFalse(empty)
        self.assertIn("Conflicting", warnings[0])

    def test_earlier_conflict_with_later_updates(self):
        first = self.share()
        retained = first.with_name(first.stem + "-prior.json")
        shutil.copyfile(first, retained)
        second = self.share()
        self.share(self.b, "Sam")
        self.reader.read(NOW)
        self.share()
        late = team.Folder(self.path)
        self.assertEqual(max(d["revision"] for d in late.read(NOW)[0]), 3)
        bundle = json.loads(second.read_text())
        bundle["snapshot"]["owner"] = "Other"
        bundle["sha256"] = team.digest(bundle["snapshot"])
        duplicate = second.with_name(second.stem + "-duplicate.json")
        duplicate.write_bytes(team.encoded(bundle))
        for reader in [self.reader, late, team.Folder(self.path)]:
            docs, warnings = reader.read(NOW)
            self.assertIn("revision 2 and later withheld", warnings[0])
            self.assertEqual({d["owner"]: d["revision"] for d in docs}, {"Riley": 1, "Sam": 1})
        retained.unlink()
        docs, warnings = team.Folder(self.path).read(NOW)
        self.assertEqual([d["owner"] for d in docs], ["Sam"])
        duplicate.unlink()
        self.assertEqual(max(d["revision"] for d in late.read(NOW)[0]), 3)
        self.assertFalse(late.warnings)

    def test_identity_ambiguity_and_graph_cycles(self):
        self.assertEqual(
            team.reference("https://JIRA.example.org/browse/dev-12"),
            "https://jira.example.org/browse/DEV-12",
        )
        self.assertIsNone(team.reference("DEV-12"))
        self.assertIsNone(team.reference("https://example.org/private?key=123"))
        self.a.write("Y", "link", "Riley", refs=[REF, "demo/portal#6"])
        self.share()
        self.assertTrue(any("Multiple references" in node["problems"] for node in self.board()["items"]))
        self.b.write("X", "parent", "Sam", parent=None)
        self.b.write("F", "parent", "Sam", parent="X")
        self.share(self.b, "Sam")
        info = self.board()
        self.assertEqual(sum("Circular parent links" in r["problems"] for r in info["items"]), 2)
        self.b.write("F", "parent", "Sam", parent=None)
        self.b.write("X", "parent", "Sam", parent="Y")
        self.share(self.b, "Sam")
        self.assertTrue(any("Different parents" in node["problems"] for node in self.board()["items"]))
        with patch.object(team_view, "PAGE_SIZE", 2):
            self.assertTrue(self.board()["more"])
            self.assertEqual(self.board(page=99)["page"], 1)

    def test_validation_and_publication_failure_preserve_prior_data(self):
        with self.assertRaises(Error):
            team.publish(self.a, self.path, ["missing"], "Riley")
        path = self.share()
        with patch.object(team.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            self.share()
        self.assertEqual(len(list(self.path.iterdir())), 1)
        self.assertEqual(team.read_file(path)["revision"], 1)
        self.a.db.execute("DELETE FROM metadata WHERE key='team_revision'")
        self.a.db.commit()
        with self.assertRaisesRegex(Error, "newer copy"):
            self.share()
        good = team.read_file(path)
        for bad in (
            dict(good, version=2),
            dict(good, issues=[{}]),
            dict(good, issues=[dict(good["issues"][0], parent="unknown")]),
        ):
            with self.assertRaises(Error):
                team.validate(bad)
        with patch.object(team, "MAX_BYTES", 3), self.assertRaises(Error):
            team.read_file(path)

    def test_opened_snapshot_must_match_checked_file(self):
        path = self.share()
        folder = team.Folder(self.path)
        original, _ = folder.read(NOW)
        self.assertEqual(len(original), 1)
        other = self.base / "other.json"
        other.write_bytes(path.read_bytes())
        other_stat = other.stat()
        os.utime(path, (NOW - 1, NOW - 1))
        with patch.object(team.os, "fstat", return_value=other_stat):
            current, warnings = folder.read(NOW)
        self.assertEqual(current, original)
        self.assertIn("invalid snapshot", warnings[0])
        self.assertEqual(folder.read(NOW), (original, []))

    def test_snapshot_reader_rejects_non_regular_entry(self):
        path = self.share()
        path.unlink()
        path.mkdir()
        with self.assertRaisesRegex(Error, "regular snapshot"):
            team.read_file(path)

    def test_cli_and_conditional_team_refresh(self):
        output = io.StringIO()
        with patch.dict(os.environ, {"DAILIES_DB": str(self.base / "A")}), redirect_stdout(output):
            self.assertEqual(
                cli.main(
                    ["share", "--folder", str(self.path), "--project", "Portal", "--as", "Riley", "--json"]
                ),
                0,
            )
        self.assertEqual(json.loads(output.getvalue())["issues"], 3)

        def query(tag=None):
            return web.view(self.base / "missing", "view=team", tag, False, shared=self.reader)

        _, tag, result = query()
        self.assertTrue(result["configured"])
        self.assertEqual(query(tag), (304, tag, None))
        self.share(self.b, "Sam")
        self.assertEqual(query(tag)[2]["team"]["count"], 4)
        self.assertFalse(web.view(self.base / "missing", "view=team", None, False)[2]["configured"])
        with (
            patch.object(web.ThreadingHTTPServer, "serve_forever"),
            patch.object(web.webbrowser, "open") as launch,
            redirect_stdout(output),
        ):
            self.assertEqual(cli.main(["web", "--team-folder", str(self.path)]), 0)
            self.assertTrue(launch.call_args.args[0].endswith("#view=team"))
        with self.assertRaisesRegex(Error, "isolated demo"):
            cli.main(["web", "--team-folder", str(self.path), "--demo"])
        self.assertFalse((self.base / "missing").exists())
