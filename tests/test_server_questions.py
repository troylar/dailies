"""Who may end a question that is open for a person, by every route that changes a task."""

import io
import json
import unittest
from contextlib import closing, redirect_stdout

from dailies.storage import Store

try:
    from dailies.server import cli
    from dailies.server.access import Refused
    from dailies.server.roles import Role
    from dailies.server.sqlite_projects import Projects
    from tests.server_kit import OWNER
    from tests.test_server_web import Web
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

ASKED, MANAGER, OTHER = "pat@example.com", "max@example.com", "mel@example.com"
CLOSING = ("start", "done", "wait", "pause", "drop")


class Questions(Web):
    def setUp(self):
        super().setUp()
        self.work = Projects(self.access, self.server.settings.folder)
        self.work.add(self.terminal, "Portal")
        self.pat = self.person("pat", Role.MEMBER, "Portal")
        self.max = self.person("max", Role.MANAGER, "Portal")
        self.mel = self.person("mel", Role.MEMBER, "Portal")
        self.keys = {
            email: self.access.add_key(self.access.act_as(email), "bot", ["Portal"])[1]
            for email in (ASKED, MANAGER, OTHER, OWNER)
        }
        tasks = [f"Task {number}" for number in range(1, 30)]
        self.work.call(self.terminal, "Portal", "create_issue", dict(key="A-1", title="x", tasks=tasks))
        self.used = 0
        project = self.access.projects(self.terminal)[0]
        self.file = self.server.settings.folder / "projects" / f"{project.id}.db"

    def question(self, on=ASKED, action="start"):
        """Open a question on a task that nobody has used yet."""
        self.used += 1
        task = str(self.used)
        self.change(self.terminal, task, "wait", text="Ship it?", waiting_on=on)
        return task

    def change(self, caller, task, action, **more):
        fields = dict(issue="A-1", task=task, action=action, **more)
        return self.work.call(caller, "Portal", "change_task", fields)

    def status(self, task):
        store = Store(self.file, read_only=True, existing=True)
        with closing(store.db):
            return store.read("A-1").tasks[int(task)].status

    def fields(self, action):
        return dict(text="Why") if action in ("drop", "wait", "fail") else {}

    def post(self, browser, task, action):
        body = dict(project="Portal", issue="A-1", task=task, action=action, **self.fields(action))
        return browser.post("/api/task", body)

    def send(self, email, task, action):
        arguments = dict(issue="A-1", task=task, action=action, **self.fields(action))
        body = dict(
            project="Portal", tool="change_task", arguments=arguments, id=f"{email} {task} {action}"
        )
        return self.server.browser("192.0.2.90").post(
            "/api/assistant", body, Authorization=f"Bearer {self.keys[email]}"
        )

    def test_no_key_closes_a_question_not_even_the_asked_persons_or_a_managers(self):
        for action in CLOSING:
            task = self.question()
            for email in (ASKED, MANAGER, OTHER, OWNER):
                with self.subTest(action=action, key=email):
                    reply = self.send(email, task, action)
                    self.assertEqual(reply.status_code, 403, reply.text)
                    error = reply.json()["error"]
                    self.assertIn(f"A key cannot close it: {ASKED} answers it on the server's page", error)
                    self.assertIn("a manager closes it with dailies-server call change_task", error)
                    caller = self.access.use_key(self.keys[email])
                    with self.assertRaisesRegex(Refused, "A key cannot close it"):
                        self.change(caller, task, action, **self.fields(action))
                    self.assertEqual(self.status(task), "waiting")

    def test_a_session_closes_it_only_for_the_person_asked_or_a_manager(self):
        for action in CLOSING:
            task = self.question()
            with self.subTest(action=action, who=OTHER):
                reply = self.post(self.mel, task, action)
                self.assertEqual(reply.status_code, 403, reply.text)
                self.assertIn("Only they or a manager", reply.json()["error"])
                self.assertIn("dailies-server call change_task", reply.json()["error"])
                self.assertEqual(self.status(task), "waiting")
            for who, browser in ((ASKED, self.pat), (MANAGER, self.max)):
                with self.subTest(action=action, who=who):
                    task = self.question()
                    self.assertEqual(self.post(browser, task, action).status_code, 200)

    def test_a_result_is_held_to_the_same_rule(self):
        self.work.call(self.terminal, "Portal", "add_tasks", dict(issue="A-1", tasks=["Check"], test=True))
        task = "30"
        self.change(self.terminal, task, "wait", text="Ship it?", waiting_on=ASKED)
        for action in ("pass", "fail"):
            with self.assertRaisesRegex(Refused, "A key cannot close it"):
                self.change(self.access.use_key(self.keys[ASKED]), task, action, **self.fields(action))
        self.assertEqual(self.post(self.mel, task, "pass").status_code, 403)
        self.assertEqual(self.post(self.pat, task, "pass").status_code, 200)

    def command(self, email, task, action):
        fields = json.dumps(dict(issue="A-1", task=task, action=action, **self.fields(action)))
        settings = str(self.server.home / "settings.toml")
        words = ["--settings", settings, "--as", email, "call", "change_task", "--project", "Portal"]
        with redirect_stdout(io.StringIO()):
            cli.main([*words, "--with", fields])

    def test_a_manager_closes_it_with_the_server_command_the_guide_names(self):
        for action in CLOSING:
            task = self.question()
            with self.subTest(action=action):
                with self.assertRaisesRegex(Refused, "Only they or a manager"):
                    self.command(OTHER, task, action)
                self.assertEqual(self.status(task), "waiting")
                self.command(MANAGER, task, action)
                expected = dict(start="active", done="done", wait="waiting", pause="todo", drop="dropped")
                self.assertEqual(self.status(task), expected[action])

    def events(self):
        store = Store(self.file, read_only=True, existing=True)
        with closing(store.db):
            return store.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    def test_a_refused_change_saves_nothing_even_when_it_is_sent_again(self):
        # An older computer sends the same body, with the same change id, and gets the same answer.
        task = self.question()
        before = self.events()
        for _ in range(2):
            self.assertEqual(self.send(ASKED, task, "done").status_code, 403)
        self.assertEqual(self.events(), before)

    def test_the_host_command_follows_the_person_it_acts_for(self):
        task = self.question()
        with self.assertRaisesRegex(Refused, "Only they or a manager"):
            self.change(self.access.act_as(OTHER), task, "done")
        self.change(self.access.act_as(MANAGER), task, "done")
        self.assertEqual(self.status(task), "done")

    def test_a_refusal_is_recorded(self):
        task = self.question()
        self.post(self.mel, task, "done")
        entry = self.last(refused=True)
        self.assertEqual(
            (entry.action, entry.subject, entry.detail),
            ("task.answer", f"A-1 #{task}", "the question is for somebody else"),
        )

    def test_a_wait_that_names_nobody_stays_as_it_was(self):
        self.change(self.terminal, "1", "wait", text="Blocked on a build")
        self.assertEqual(self.send(OTHER, "1", "start").status_code, 200)

    def test_a_name_nobody_here_has_is_for_any_person_but_no_key(self):
        task = self.question(on="the vendor")
        self.assertEqual(self.send(ASKED, task, "done").status_code, 403)
        self.assertEqual(self.post(self.mel, task, "done").status_code, 200)

    def test_repeating_the_same_wait_changes_nothing_and_is_allowed(self):
        task = self.question()
        again = self.change(
            self.access.use_key(self.keys[OTHER]), task, "wait", text="Ship it?", waiting_on=ASKED
        )
        self.assertEqual(again["result"], "already so")

    def asks(self, browser):
        return browser.get("/api/issue", project="Portal", issue="A-1").json()["asks"]

    def answer(self, browser, task, asked, words):
        body = dict(project="Portal", key="A-1", task=int(task), asked=asked, text=words)
        return browser.post("/api/answer", body)

    def test_a_manager_sees_who_was_asked_apart_from_what_needs_them(self):
        self.question()
        [ask] = self.asks(self.max)
        self.assertEqual((ask["on"], ask["other"]), (ASKED, True))
        self.assertEqual(self.max.get("/api/work", view="now").json()["now"]["needs_you"], [])
        self.assertEqual(self.asks(self.mel), [])
        [own] = self.asks(self.pat)
        self.assertNotIn("other", own)

    def test_a_managers_answer_is_theirs_and_the_first_one_stands(self):
        task = self.question()
        [ask] = self.asks(self.max)
        self.assertEqual(self.answer(self.mel, task, ask["at"], "No").status_code, 400)
        self.assertEqual(self.answer(self.max, task, ask["at"], "Yes").status_code, 200)
        store = Store(self.file, read_only=True, existing=True)
        with closing(store.db):
            saved = store.read("A-1").tasks[int(task)].answer
        self.assertEqual((saved["by"], saved["text"]), (MANAGER, "Yes"))
        late = self.answer(self.pat, task, ask["at"], "No")
        self.assertIn(f"{MANAGER} already answered this", late.json()["error"])
        self.assertEqual(self.asks(self.max), [])

    def test_no_managers_key_answers_or_is_told_of_anothers_question(self):
        task = self.question()
        [ask] = self.asks(self.max)
        caller = self.access.use_key(self.keys[MANAGER])
        self.assertEqual(self.work.asks(caller, "Portal", "A-1"), [])
        with self.assertRaisesRegex(Exception, "This question is for pat@example.com"):
            self.work.answer(caller, "Portal", "A-1", int(task), ask["at"], "Yes")
        self.assertEqual(self.status(task), "waiting")


if __name__ == "__main__":
    unittest.main()
