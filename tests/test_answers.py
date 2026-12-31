"""Answering a request: who may answer, what is stored and who finds it."""

import json
import os
import threading
from contextlib import closing
from http.client import HTTPConnection
from unittest.mock import patch

from dailies import mcp, seen, web
from dailies.storage import Store
from dailies.tracker import Error, Feature
from tests.test_status_updates import UpdateCase


class AnswerCase(UpdateCase):
    """Sam is the person at this computer. Codex works for Sam. Maya is a teammate."""

    def setUp(self):
        super().setUp()
        self.command("add", "WEB-5", "Pick a color")

    def ask(self, text="Which color?", on="Sam", *, user="Sam", agent="Codex", task="1"):
        with patch.dict(os.environ, DAILIES_USER=user, DAILIES_AGENT=agent):
            self.command("wait", "WEB-5", task, text, "--on", on)

    def refused(self, message, *args):
        before = self.rows()
        with self.assertRaisesRegex(Error, message):
            self.command("answer", "WEB-5", *args)
        self.assertEqual(self.rows(), before)

    def task(self):
        return self.data("show", "WEB-5")["tasks"][0]


class Answers(AnswerCase):
    def test_an_answer_never_hides_a_failure(self):
        self.ask()
        self.command("answer", "WEB-5", "1", "Rust")
        self.assertEqual(self.data("show", "WEB-5")["resume"]["label"], "Answered")
        self.command("add", "WEB-5", "Check the contrast", "--test")
        self.command("result", "WEB-5", "2", "fail", "Too pale")
        resume = self.data("show", "WEB-5")["resume"]
        self.assertEqual(resume["label"], "Investigate failure")
        self.assertIn("Too pale", resume["action"])

    def test_answer_ends_the_wait_and_stays_until_the_task_moves_on(self):
        self.ask()
        before = self.rows()
        self.assertRegex(self.command("answer", "WEB-5", "1", "Rust"), "Sam answered #1 Rust")
        self.assertEqual(self.rows(), before + 1)
        event = self.events()[-1]
        # A version without answers reads a pause that returns the task to the queue.
        self.assertEqual(
            (event["kind"], event["state"], event["detail"], event["answer"]),
            ("pause", "todo", "Rust", True),
        )
        self.assertGreaterEqual(event["wait_seconds"], 0)
        task = self.task()
        self.assertEqual(task["status"], "todo")
        self.assertIsNotNone(task["waits"][0]["end"])
        answer = task["answer"]
        self.assertEqual(
            {k: answer[k] for k in ("text", "by", "question", "asked_by", "asked_for")},
            dict(text="Rust", by="Sam", question="Which color?", asked_by="Codex", asked_for="Sam"),
        )
        shown = self.command("show", "WEB-5")
        self.assertIn("Codex asked: Which color?", shown)
        self.assertIn("Sam answered: Rust", shown)
        self.assertIn("#1 Pick a color · Sam: Rust", shown)
        self.assertIn("Answered, ready to resume", self.command("now"))
        self.assertIn("ANSWERED", self.command("changelog", "WEB-5"))
        [item] = self.data("attention", "--mine")
        self.assertEqual(
            (item["kind"], item["text"]), ("answered", "#1 Pick a color · Sam answered Codex: Rust")
        )
        self.command("start", "WEB-5", "1")
        self.assertNotIn("answer", self.task())
        self.assertEqual(self.data("attention", "--mine"), [])

    def test_only_the_person_asked_can_answer(self):
        self.refused("not waiting for an answer", "1", "Rust")
        self.ask(on="Maya")
        self.refused("This question is for Maya", "1", "Rust")
        self.command("wait", "WEB-5", "1", "Anyone?")
        self.refused("names nobody", "1", "Rust")
        self.ask(on="sAM")
        self.refused("up to 2,000", "1", "x" * 2001)
        self.command("answer", "WEB-5", "1", "x" * 2000)
        self.refused("Sam already answered", "1", "Gold")

    def test_a_secret_is_refused(self):
        self.ask()
        self.refused("Blocked answer", "1", "ghp_" + "a1B2" * 9)

    def test_answers_survive_a_rebuild(self):
        self.ask()
        self.command("answer", "WEB-5", "1", "Rust")

        def summary():
            with closing(Store(self.path).db) as db:
                return json.loads(
                    db.execute("SELECT body FROM summaries WHERE feature='WEB-5'").fetchone()[0]
                )

        before = summary()
        self.assertEqual([row["text"] for row in before["answers"]], ["Rust"])
        store = Store(self.path)
        with closing(store.db), store.db:
            store.rebuild_summaries()
        self.assertEqual(summary()["answers"], before["answers"])

    def test_a_person_who_asked_finds_the_answer_in_the_inbox(self):
        self.ask(user="Maya", agent="Maya")
        self.command("answer", "WEB-5", "1", "Rust")
        self.assertEqual(self.data("inbox")["items"], [])
        self.assertEqual(self.data("attention", "--mine"), [])
        with patch.dict(os.environ, DAILIES_USER="Maya"):
            [item] = self.data("inbox")["items"]
            self.assertEqual(
                (item["category"], item["author"], item["subject"], item["task"]),
                ("following", "Sam", "Answered: Rust", 1),
            )
            self.assertEqual([row["kind"] for row in self.data("attention", "--mine")], ["answered"])
            self.command("start", "WEB-5", "1")
            self.assertEqual(self.data("inbox")["items"], [])

    def test_an_assistant_reads_answers_through_mcp(self):
        self.ask()
        caller = mcp.Caller(self.path, "Sam", "Codex")

        def find():
            return mcp.find_issues(caller, query="WEB-5")["issues"][0]

        self.assertNotIn("answers", find())
        self.command("answer", "WEB-5", "1", "Rust")
        self.assertEqual(
            find()["answers"],
            [dict(name="Pick a color", question="Which color?", text="Rust", task=1, by="Sam")],
        )


class AnswerOnThePage(AnswerCase):
    def serve(self, path=None, sample=False, **options):
        http = self.enterContext(web.server(path or self.path, 0, sample, **options))
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(http.shutdown)
        self.host = f"127.0.0.1:{http.server_port}"
        return http

    def call(self, method, path, body=None, **changes):
        headers = {"Origin": "http://" + self.host, "X-Dailies": "1", "Content-Type": "application/json"}
        with closing(HTTPConnection(self.host, timeout=4)) as connection:
            connection.request(method, path, body and json.dumps(body), headers | changes)
            response = connection.getresponse()
            content = response.read()
            return response.status, json.loads(content) if content.startswith(b"{") else content

    def request(self):
        [need] = self.call("GET", "/api/work?view=now")[1]["now"]["needs_you"]
        return need, dict(key=need["key"], task=need["task"], asked=need["at"], text="Rust\n and  gold ")

    def test_saves_without_edit(self):
        self.ask("Which color? " + "Details. " * 60)
        self.serve()
        need, body = self.request()
        self.assertTrue(self.call("GET", "/api/work?view=now")[1]["canAnswer"])
        self.assertEqual(need["task_name"], "Pick a color")
        self.assertLess(len(need["text"]), len(need["question"]))
        self.assertEqual(self.call("POST", "/api/answer", body)[0], 204)
        self.assertEqual(self.task()["answer"]["text"], "Rust and gold")
        self.assertEqual(self.events()[-1]["origin"], "Web")
        status, reply = self.call("POST", "/api/answer", body)
        self.assertEqual(
            (status, reply["error"]), (409, "Sam already answered this: “Rust and gold” Nothing was saved.")
        )
        # Everything else still needs --edit.
        self.assertEqual(self.call("POST", "/api/task", body)[0], 404)
        entry = self.call("GET", "/api/work?key=WEB-5")[1]["issue"]
        self.assertEqual(entry["events"][0]["label"], "Answered")
        self.assertEqual(entry["standing"]["text"], "Answered, ready to resume")

    def test_a_changed_question_keeps_waiting(self):
        self.ask()
        self.serve()
        _, body = self.request()
        self.ask("Which font?")
        rows = self.rows()
        status, reply = self.call("POST", "/api/answer", body)
        self.assertEqual(status, 409)
        self.assertIn("The question changed", reply["error"])
        for change in (dict(text=5), dict(text=" \n "), dict(task="1"), dict(asked=None), dict(extra=1)):
            with self.subTest(change):
                self.assertEqual(self.call("POST", "/api/answer", self.request()[1] | change)[0], 409)
        self.assertEqual(self.call("POST", "/api/answer", ["WEB-5"])[0], 409)
        self.assertEqual(self.call("POST", "/api/answer", body, Origin="http://example.com")[0], 403)
        self.assertEqual(self.rows(), rows)

    def test_two_windows_store_one_answer(self):
        self.ask()
        self.serve()
        _, body = self.request()
        rows, found = self.rows(), []
        threads = [
            threading.Thread(target=lambda: found.append(self.call("POST", "/api/answer", body)[0]))
            for _ in range(4)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(found), [204, 409, 409, 409])
        self.assertEqual(self.rows(), rows + 1)

    def test_demo_and_protected_workspaces_stay_read_only(self):
        self.ask()
        self.serve(sample=True)
        self.assertNotIn("canAnswer", self.call("GET", "/api/work?view=now")[1])
        self.assertEqual(self.call("POST", "/api/answer", {})[0], 404)
        with patch.object(web.vault, "selected", return_value=True):
            self.assertFalse(self.serve().answers)
            self.assertTrue(self.serve(edit=True).answers)

    def test_lists_answers_since_the_last_visit(self):
        self.ask()
        self.command("answer", "WEB-5", "1", "Rust")
        self.assertEqual(seen.summarize(Feature(self.events()), 0, 0)["counts"]["Answers"], 1)
