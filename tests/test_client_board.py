"""Offline board export should include only the curated input."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, client_board
from dailies.policy import ConfigError
from dailies.tracker import Error

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "client-board.yaml"


class ClientBoard(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.input = self.root / "input.yaml"
        self.output = self.root / "board.html"
        self.document = client_board.read(EXAMPLE)
        self.db = self.root / "absent.db"

    def run_export(self, *options):
        self.input.write_text(json.dumps(self.document))
        with patch.dict(os.environ, DAILIES_DB=str(self.db)), redirect_stdout(io.StringIO()) as out:
            cli.main(["client-board", str(self.input), "-o", str(self.output), *options])
        self.assertFalse(self.db.exists())
        return out.getvalue()

    def test_export_escapes_script_boundary_and_labels_revision(self):
        self.document["stories"][0]["title"] = '</script><img src="https://example.invalid">'
        report = json.loads(self.run_export("--json"))
        self.assertEqual((report["revision"], report["stories"]), (12, 3))
        body = self.output.read_text()
        self.assertNotIn("</script><img", body)
        self.assertIn(r"\u003c/script>", body)
        self.assertEqual(body.count("</script>"), 1)
        self.assertIn("Offline client board", self.run_export())

    def test_output_must_be_separate_html(self):
        for dest in (self.input, self.root / "out.md"):
            with self.assertRaises(Error):
                client_board.export(str(self.input), str(dest), False)
        same = self.root / "same.html"
        same.write_text("original")
        with self.assertRaisesRegex(Error, "separate"):
            client_board.export(str(same), str(same), False)
        self.assertEqual(same.read_text(), "original")

    def test_invalid_inputs_are_rejected_before_writing(self):
        for payload, error in ((b" " * 65_537, Error), (b"\xff", ConfigError), (b"{}", Error)):
            self.input.write_bytes(payload)
            with self.assertRaises(error):
                client_board.export(str(self.input), str(self.output), False)
        self.document["revision"] = True
        with self.assertRaises(Error):
            self.run_export()
        self.document["revision"] = 1
        saved = self.document["stories"]
        self.document["stories"] = []
        with self.assertRaises(Error):
            self.run_export()
        self.document["stories"] = saved
        story = saved[0]
        story["private"] = "exclude"
        with self.assertRaises(Error):
            self.run_export()
        story.pop("private")
        story["id"] = saved[1]["id"]
        with self.assertRaises(Error):
            self.run_export()
        story["id"] = "Custom"
        story["title"] = "x" * 121
        with self.assertRaises(Error):
            self.run_export()
        self.assertFalse(self.output.exists())

    def test_optional_blank_fields(self):
        self.document["stories"][0].update(note="", update="")
        self.assertIn("Offline client board", self.run_export())

    def request(self, **updates):
        path = self.root / "request.json"
        request = {
            "version": 2,
            "board": self.document["name"],
            "baseRevision": self.document["revision"],
            "boardDigest": client_board.digest(self.document),
            "orderedStories": [item["id"] for item in reversed(self.document["stories"])],
        }
        path.write_text(json.dumps(dict(request, **updates)))
        return path

    def review(self, request, *options):
        self.input.write_text(json.dumps(self.document))
        with patch.dict(os.environ, DAILIES_DB=str(self.db)), redirect_stdout(io.StringIO()) as out:
            cli.main(["client-priority", str(self.input), str(request), *options])
        self.assertFalse(self.db.exists())
        return out.getvalue()

    def test_review_then_accept_into_new_revision(self):
        request = self.request()
        report = json.loads(self.review(request, "--json"))
        self.assertEqual([row["requested"] for row in report["moves"]], [1, 3])
        self.assertIn("Review digest", self.review(request))
        updated = self.root / "next.yaml"
        args = ("--accept", report["digest"], "-o", str(updated))
        self.assertIn("Accepted priority revision 13", self.review(request, *args))
        actual = client_board.read(updated)
        self.assertEqual(actual, dict(self.document, revision=13, stories=self.document["stories"][::-1]))
        self.assertEqual(client_board.read(self.input), self.document)
        with self.assertRaises(FileExistsError):
            self.review(request, *args)

    def test_priority_receipt_matches_the_returned_board(self):
        request = self.request()
        review = json.loads(self.review(request, "--json"))
        updated = self.root / "next.yaml"
        self.review(request, "--accept", review["digest"], "-o", str(updated))
        board = client_board.read(updated)
        args = ["client-board", str(updated), "-o", str(self.output), "--json"]
        with patch.dict(os.environ, DAILIES_DB=str(self.db)), redirect_stdout(io.StringIO()) as out:
            cli.main([*args, "--receipt", str(self.input), str(request)])
        receipt = json.loads(out.getvalue())["receipt"]
        self.assertEqual(receipt, {"previous": 12, "moves": review["moves"]})
        payload = self.output.read_text().split("const board=", 1)[1].split(";\n", 1)[0]
        self.assertEqual(
            json.loads(payload),
            dict(board, digest=client_board.digest(board), receipt=receipt, rehearse=False),
        )
        self.assertFalse(self.db.exists())
        self.assertNotIn(str(self.root), self.output.read_text())
        report = json.loads(self.run_export("--rehearse", "--json"))
        self.assertTrue(report["rehearse"])
        self.assertIn('"rehearse": true', self.output.read_text())
        with redirect_stdout(io.StringIO()) as message:
            client_board.export(
                str(updated), str(self.output), False, receipt=[str(self.input), str(request)]
            )
        self.assertIn("revision 12 → 13", message.getvalue())

    def test_receipt_rejects_unrelated_revisions_and_preserves_output(self):
        request = self.request()
        self.input.write_text(json.dumps(self.document))
        self.output.write_text("unchanged")
        previous = self.root / "previous.yaml"
        previous.write_bytes(self.input.read_bytes())
        args = ["--receipt", str(previous), str(request)]
        with self.assertRaisesRegex(Error, "separate"):
            client_board.export(
                str(self.input), str(self.output), False, receipt=[str(self.output), str(request)]
            )
        with redirect_stdout(io.StringIO()) as message:
            client_board.export(str(self.input), str(self.root / "practice.html"), False, rehearse=True)
        self.assertIn("Practice only", message.getvalue())
        for revision, reverse, edit in [
            (12, True, False),
            (14, True, False),
            (13, False, False),
            (13, True, True),
        ]:
            self.document["revision"] = revision
            self.document["stories"] = client_board.read(previous)["stories"][:: -1 if reverse else 1]
            if edit:
                self.document["stories"][0]["note"] = "Private change"
            with self.assertRaisesRegex(Error, "exact next board"):
                self.run_export(*args)
        self.document = client_board.read(previous)
        self.request(orderedStories=[story["id"] for story in self.document["stories"]])
        self.document["revision"] += 1
        with self.assertRaisesRegex(Error, "exact next board"):
            self.run_export(*args)
        self.assertEqual(self.output.read_text(), "unchanged")

    def test_review_rejects_stale_and_invalid_requests(self):
        request = self.request()
        self.document["stories"][0]["status"] = "Ready"
        with self.assertRaisesRegex(Error, "different board revision"):
            self.review(request)
        for changes in (
            {"baseRevision": 42},
            {"board": "Different"},
            {"baseRevision": 12.0},
            {"version": 1},
            {"orderedStories": None},
            {"orderedStories": ["HB-41"]},
            {"orderedStories": [None, "HB-38", "HB-52"]},
            {"orderedStories": ["HB-41"] * 3},
        ):
            with self.assertRaises(Error):
                self.review(self.request(**changes))
        for bad, exception in (
            (b" " * 8193, Error),
            (b'{"key":1,"key":2}', ConfigError),
            (b"\xff", ConfigError),
        ):
            request.write_bytes(bad)
            with self.assertRaises(exception):
                self.review(request)

    def test_acceptance_requires_exact_review_and_new_revision(self):
        request = self.request()
        report = json.loads(self.review(request, "--json"))
        with self.assertRaisesRegex(Error, "together"):
            self.review(request, "--accept", report["digest"])
        with self.assertRaisesRegex(Error, "digest changed"):
            self.review(request, "--accept", "0" * 64, "-o", str(self.root / "never.yaml"))
        with self.assertRaisesRegex(Error, "new YAML"):
            self.review(request, "--accept", report["digest"], "-o", str(self.output))
        unchanged = [story["id"] for story in self.document["stories"]]
        request = self.request(orderedStories=unchanged)
        report = json.loads(self.review(request, "--json"))
        with self.assertRaisesRegex(Error, "changed order"):
            self.review(request, "--accept", report["digest"], "-o", str(self.root / "never.yaml"))

    def test_acceptance_does_not_create_an_oversized_board(self):
        from unittest.mock import patch

        request = self.request()
        board = self.document
        report = json.loads(self.review(request, "--json"))
        board["stories"][0]["description"] = "x" * 65_537
        with (
            patch.object(client_board, "read", return_value=board),
            patch.object(client_board, "read_request", return_value=json.loads(request.read_text())),
            self.assertRaisesRegex(Error, "Shorten"),
        ):
            self.review(request, "--accept", report["digest"], "-o", str(self.root / "large.yaml"))

    def feedback(self, **updates):
        request = self.root / "feedback.json"
        content = {
            "version": 1,
            "board": self.document["name"],
            "baseRevision": self.document["revision"],
            "boardDigest": client_board.digest(self.document),
            "notes": [{"story": "HB-38", "text": "Add entrance width.\nInclude the unit."}],
        }
        request.write_text(json.dumps(dict(content, **updates)))
        return request

    def read_feedback(self, request, *options):
        self.input.write_text(json.dumps(self.document))
        with patch.dict(os.environ, DAILIES_DB=str(self.db)), redirect_stdout(io.StringIO()) as out:
            cli.main(["client-feedback", str(self.input), str(request), *options])
        self.assertFalse(self.db.exists())
        return out.getvalue()

    def conversation(self):
        messages = [
            dict(id="door", author="client", text="Will a wheelchair fit?"),
            dict(id="width", author="team", text="Show the width in <cm>?", replyTo="door"),
        ]
        self.document["stories"][2]["messages"] = messages
        return messages

    def test_scoped_reply_review_and_link(self):
        from contextlib import closing

        from dailies import discussions
        from dailies.storage import Store

        messages = self.conversation()
        self.run_export()
        note = dict(story="HB-38", text="Yes please", replyTo="width")
        request = self.feedback(version=3, notes=[note, dict(story="HB-52", text="Later")])
        result = json.loads(
            self.read_feedback(request, "--report", str(self.root / "review.html"), "--json")
        )
        reply, other = result["notes"]
        self.assertEqual(reply["replyTo"], "width")
        self.assertNotIn("replyTo", other)
        self.assertIn("Show the width in &lt;cm&gt;?", (self.root / "review.html").read_text())
        for output in (self.read_feedback(request), self.link_feedback(request, output_json=False)):
            self.assertIn("Reply to team · width", output)
            self.assertIn(messages[1]["text"], output)
        preview = self.link_feedback(request)
        self.assertFalse(self.db.exists())
        with closing((store := Store(self.db)).db):
            store.write("WORK-1", "plan", "Reviewer", title="Issue under review")
            linked = self.link_feedback(request, "--accept", preview["digest"])
            recorded = discussions.get(store.db, "WORK-1", linked["message"])
            self.assertIn("width", recorded["title"])
            self.assertEqual(recorded["text"], "Yes please")
            self.feedback(version=3, notes=[dict(note, replyTo="door")])
            with self.assertRaisesRegex(Error, "digest changed"):
                self.link_feedback(request, "--accept", preview["digest"])
        messages[1]["text"] = "A different question"
        with self.assertRaisesRegex(Error, "different board"):
            self.read_feedback(request)

    def test_reject_unpublished_message_targets(self):
        self.conversation()
        for version, story, target in [
            (2, "HB-38", "width"),
            (3, "HB-52", "width"),
            (3, "HB-38", "missing"),
            (3, "HB-38", []),
        ]:
            request = self.feedback(version=version, notes=[dict(story=story, text="Yes", replyTo=target)])
            with self.assertRaises(Error):
                self.read_feedback(request)
        self.assertFalse(self.db.exists())

    def test_validate_curated_messages(self):
        messages = self.conversation()
        original = messages[0]
        for invalid in (
            None,
            [original] * 21,
            [original, original],
            [messages[1]],
            [dict(original, author="admin")],
            [dict(original, replyTo="door")],
            [dict(original, text="")],
            [dict(original, id="!")],
            [dict(original, internal="private")],
            [dict(original, author=[])],
            [dict(original, replyTo=[])],
            [None],
        ):
            self.document["stories"][2]["messages"] = invalid
            with self.assertRaises(Error):
                self.run_export()
        self.document["stories"][2]["messages"] = messages
        self.document["stories"][0]["messages"] = [original]
        with self.assertRaises(Error):
            self.run_export()
        self.assertFalse(self.output.exists())

    def test_feedback_displays_story_and_handles_multiline_text(self):
        request = self.feedback()
        self.assertIn("    Include the unit.", self.read_feedback(request))
        result = json.loads(self.read_feedback(request, "--json"))
        self.assertEqual(result["notes"][0]["title"], "Show accessible rooms")
        self.assertEqual(result["notes"][0]["text"].count("\n"), 1)
        self.assertEqual(result["revision"], 12)
        destination = self.root / "text-only.html"
        self.read_feedback(request, "--report", str(destination))
        self.assertNotIn("<img ", destination.read_text())

    def test_feedback_rejects_other_boards_control_text_and_attachments(self):
        for changes in (
            {"version": True},
            {"baseRevision": 11},
            {"notes": []},
            {"notes": [{"story": "Elsewhere", "text": "Sample"}]},
            {"notes": [{"story": "HB-38", "text": "x\x1b[4m"}]},
            {"notes": [{"story": "HB-38", "text": "x", "attachment": "anything"}]},
        ):
            with self.assertRaises(Error):
                self.read_feedback(self.feedback(**changes))
        self.assertFalse(self.db.exists())

    def test_feedback_screenshot_renders_clean_pixels_without_metadata(self):
        import base64
        import io

        try:
            from PIL import Image, PngImagePlugin
        except ImportError:
            self.skipTest("Pillow is not installed")

        raw = io.BytesIO()
        info = PngImagePlugin.PngInfo()
        info.add_text("comment", "private metadata fixture")
        Image.new("RGB", (16, 8)).save(raw, "PNG", pnginfo=info)
        note = dict(
            story="HB-38",
            text="<em>Review layout</em>",
            screenshot=base64.b64encode(raw.getvalue()).decode(),
        )
        request = self.feedback(version=2, notes=[note])
        report = self.root / "review.html"
        result = json.loads(self.read_feedback(request, "--report", str(report), "--json"))
        self.assertEqual(result["notes"][0]["screenshot"]["format"], "png")
        self.assertNotIn(note["screenshot"], report.read_text())
        self.assertIn("&lt;em&gt;", report.read_text())
        clean = client_board.screenshot(note["screenshot"])
        self.assertNotIn(b"private metadata fixture", clean)
        self.assertIn("Screenshot available", self.read_feedback(request))
        self.assertIn(
            "Offline review", self.read_feedback(request, "--report", str(self.root / "alt.html"))
        )
        with self.assertRaises(Error):
            self.read_feedback(request, "--report", str(self.root / "wrong.txt"))
        with self.assertRaisesRegex(Error, "three screenshots"):
            self.read_feedback(self.feedback(version=2, notes=[note] * 4))

    def test_invalid_screenshot_and_optional_provider(self):
        import base64
        import io
        import sys

        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")

        for value in ("", "???", "YQ==", base64.b64encode(b"x" * (1024 * 1024 + 1)).decode()):
            with self.assertRaises((Error, ConfigError)):
                client_board.screenshot(value)
        body = io.BytesIO()
        Image.new("RGB", (1025, 1)).save(body, "PNG")
        with self.assertRaises(ConfigError):
            client_board.screenshot(base64.b64encode(body.getvalue()).decode())
        with patch.dict(sys.modules, {"PIL": None}), self.assertRaisesRegex(ConfigError, "photos extra"):
            client_board.screenshot("YQ==")

    def link_feedback(self, request, *options, output_json=True, user="Reviewer"):
        self.input.write_text(json.dumps(self.document))
        argv = ["client-feedback", str(self.input), str(request), "--link", "WORK-1", "--note", "1"]
        with (
            patch.dict(os.environ, DAILIES_DB=str(self.db), DAILIES_USER=user, DAILIES_SESSION=""),
            redirect_stdout(io.StringIO()) as out,
        ):
            cli.main([*argv, *options, *(["--json"] if output_json else [])])
        return json.loads(out.getvalue()) if output_json else out.getvalue()

    def test_link_preview_binds_note_and_issue_without_opening_store(self):
        request = self.feedback()
        reviewed = self.link_feedback(request)
        self.assertEqual(reviewed["issue"], "WORK-1")
        self.assertIn("Link preview", self.link_feedback(request, output_json=False))
        self.assertFalse(self.db.exists())
        with self.assertRaisesRegex(Error, "digest changed"):
            self.link_feedback(request, "--accept", "0" * 64)
        with self.assertRaisesRegex(Error, "position"):
            self.link_feedback(request, "--note", "2")
        with self.assertRaisesRegex(Error, "separately"):
            self.link_feedback(request, "--report", str(self.output))

    def test_link_saves_private_thread_and_retries_without_duplication(self):
        from contextlib import closing

        from dailies import discussions
        from dailies.storage import Store

        request = self.feedback()
        args = ("--accept", self.link_feedback(request)["digest"])
        store = Store(self.db)
        with closing(store.db):
            with self.assertRaisesRegex(Error, "Unknown issue"):
                self.link_feedback(request, *args)
            store.write("WORK-1", "plan", "Reviewer", title="Issue under review")
            linked = self.link_feedback(request, *args)
            seq = store.latest_sequence()
            again = self.link_feedback(request, *args, user="Other Reviewer")
            self.assertTrue(again["duplicate"])
            self.assertEqual(again["message"], linked["message"])
            self.assertEqual(store.latest_sequence(), seq)
            self.assertIn("Already linked", self.link_feedback(request, *args, output_json=False))
            message = discussions.get(store.db, "WORK-1", linked["message"])
            self.assertEqual(message["text"], "Add entrance width.\nInclude the unit.")
            self.assertEqual(message["author"], "Reviewer")

    def test_attachment_and_thread_are_atomic(self):
        import base64
        import io
        from contextlib import closing

        from dailies import artifacts, discussions
        from dailies.storage import Store

        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        sink = io.BytesIO()
        Image.new("RGB", (16, 8)).save(sink, "PNG")
        note = dict(story="HB-38", text="", screenshot=base64.b64encode(sink.getvalue()).decode())
        request = self.feedback(version=2, notes=[note])
        self.assertIn("Includes screenshot", self.link_feedback(request, output_json=False))
        args = ("--accept", self.link_feedback(request)["digest"])
        store = Store(self.db)
        with closing(store.db):
            store.write("WORK-1", "plan", "Reviewer", title="Issue under review")
            seq = store.latest_sequence()
            with patch.object(discussions, "change", side_effect=Error("Test rollback")):
                with self.assertRaisesRegex(Error, "Test rollback"):
                    self.link_feedback(request, *args)
            self.assertEqual(artifacts.listing(store.db, "WORK-1"), [])
            self.assertEqual(store.latest_sequence(), seq)
            linked = self.link_feedback(request, *args)
            message = discussions.get(store.db, "WORK-1", linked["message"])
            self.assertEqual(message["text"], "Client screenshot")
            self.assertEqual(message["file"], linked["attachment"])
            self.assertEqual(artifacts.listing(store.db, "WORK-1")[0]["id"], linked["attachment"])
            self.assertEqual(self.link_feedback(request, *args)["attachment"], linked["attachment"])

    def test_import_respects_an_active_assistant_session(self):
        from contextlib import closing

        from dailies.storage import Store

        request = self.feedback()
        reviewed = self.link_feedback(request)
        store = Store(self.db)
        with closing(store.db):
            store.write("WORK-1", "plan", "Reviewer", title="Issue under review")
            before = store.latest_sequence()
            with patch.dict(
                os.environ,
                DAILIES_DB=str(self.db),
                DAILIES_USER="Reviewer",
                DAILIES_FEATURE="ANOTHER-ISSUE",
                DAILIES_SESSION="existing-session",
            ):
                with self.assertRaisesRegex(Error, "active assistant session"):
                    cli.main(
                        [
                            "client-feedback",
                            str(self.input),
                            str(request),
                            "--link",
                            "WORK-1",
                            "--note",
                            "1",
                            "--accept",
                            reviewed["digest"],
                        ]
                    )
            self.assertEqual(store.latest_sequence(), before)
