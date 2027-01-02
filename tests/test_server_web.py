"""Sign-in, sessions, passkeys and every web request, against a real app and real database files."""

import asyncio
import json
import unittest
import uuid
from contextlib import closing, redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from unittest.mock import patch

try:
    from tests.server_kit import OWNER, URL, Authenticator, Server
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

from dailies.server import serve
from dailies.server.access import Refused, SignedOut
from dailies.server.roles import Action, Role
from dailies.server.sign_in import SignIn
from dailies.server.sqlite_store import SqliteStore
from dailies.server.store import Passkey
from dailies.server.web import CHANGES, FILES, READS, Limit, Site

DAY = 86400


class Web(unittest.TestCase):
    def setUp(self):
        self.server = Server(self)
        self.access = self.server.access(self)
        self.terminal = self.access.act_as(OWNER)
        self.device = Authenticator()

    def owner(self):
        browser = self.server.browser()
        browser.sign_in(OWNER, 7, invite=self.server.invite(self, OWNER))
        self.assertEqual(browser.add_passkey(self.device).status_code, 200)
        return browser

    def person(self, name: str, role: Role, *projects: str, id: int = 0):
        email = f"{name}@example.com"
        for project in projects:
            self.access.set_role(self.terminal, email, project, role)
        browser = self.server.browser(f"192.0.2.{len(name) + 10}")
        reply = browser.sign_in(email, id or sum(name.encode()), invite=self.server.invite(self, email))
        self.assertEqual(reply.headers["location"], "/sign-in")
        return browser

    def last(self, **options):
        return self.access.log(self.terminal, 1, **options)[0][-1]


class SigningIn(Web):
    def test_an_account_alone_gives_no_access(self):
        browser = self.server.browser()
        for provider in ("github", "google"):
            reply = browser.sign_in("stranger@example.com", 99, provider)
            self.assertEqual(reply.headers["location"], "/sign-in?problem=refused")
            self.assertEqual(browser.get("/api/session").status_code, 401)
            self.assertEqual(self.last(refused=True).action, "session.start")

    def test_being_on_the_list_is_not_enough_without_the_invite(self):
        self.access.add_project(self.terminal, "Alpha")
        self.access.set_role(self.terminal, "mia@example.com", "Alpha", Role.MEMBER)
        reply = self.server.browser().sign_in("mia@example.com", 5)
        self.assertEqual(reply.headers["location"], "/sign-in?problem=refused")

    def test_an_invite_ties_the_permanent_id(self):
        for provider in ("github", "google"):
            with self.subTest(provider):
                browser = self.server.browser()
                browser.sign_in(OWNER, 7, provider, self.server.invite(self, OWNER))
                self.assertEqual(browser.get("/api/session").json()["email"], OWNER)
                # The same account works after its address changed, and the address alone does not.
                again = self.server.browser()
                self.assertEqual(
                    again.sign_in("new@example.com", 7, provider).headers["location"], "/sign-in"
                )
                other = self.server.browser()
                reply = other.sign_in(OWNER, 8, provider)
                self.assertEqual(reply.headers["location"], "/sign-in?problem=refused")

    def test_an_invite_works_once_for_its_address_and_in_time(self):
        code = self.server.invite(self, OWNER)
        browser = self.server.browser()
        self.assertIn("refused", browser.sign_in("thief@example.com", 1, invite=code).headers["location"])
        self.server.outside.account = dict(id=1, emails=[(OWNER, False)])
        query = browser.start(invite=code)
        reply = browser.get("/sign-in/github", state=query["state"][0], code="code")
        self.assertIn("refused", reply.headers["location"], "an unverified address must not count")
        self.assertEqual(browser.sign_in(OWNER, 7, invite=code).headers["location"], "/sign-in")
        self.assertIn("refused", browser.sign_in(OWNER, 7, invite=code).headers["location"])
        late = self.server.invite(self, OWNER)
        self.server.time += 3 * DAY
        self.assertIn("refused", browser.sign_in(OWNER, 7, invite=late).headers["location"])
        self.server.time += 60

    def test_one_account_cannot_become_two_people(self):
        self.access.add_project(self.terminal, "Alpha")
        self.person("mia", Role.MEMBER, "Alpha", id=7)
        self.access.set_role(self.terminal, "max@example.com", "Alpha", Role.MEMBER)
        code = self.server.invite(self, "max@example.com")
        self.server.outside.account = dict(id=7, emails=[("max@example.com", True)])
        browser = self.server.browser()
        query = browser.start(invite=code)
        reply = browser.get("/sign-in/github", state=query["state"][0], code="code")
        self.assertIn("refused", reply.headers["location"])
        self.assertEqual(self.last(refused=True).detail, "account belongs to someone else")

    def test_a_step_belongs_to_one_browser_and_works_once(self):
        code = self.server.invite(self, OWNER)
        self.server.outside.account = dict(id=7, emails=[(OWNER, True)])
        browser, other = self.server.browser(), self.server.browser()
        query = browser.start(invite=code)
        there = dict(state=query["state"][0], code="code")
        self.assertIn("again", other.get("/sign-in/github", **there).headers["location"])
        other.start()
        self.assertIn("again", other.get("/sign-in/github", **there).headers["location"])
        self.assertIn("again", browser.get("/sign-in/google", **there).headers["location"])
        self.assertIn("again", browser.get("/sign-in/github", **there).headers["location"])
        browser.start()
        self.server.time += 601
        self.assertIn("again", browser.get("/sign-in/github", **there).headers["location"])

    def test_providers_get_state_pkce_and_a_nonce(self):
        browser = self.server.browser()
        google = browser.start("google")
        for name in ("state", "nonce", "code_challenge"):
            self.assertGreaterEqual(len(google[name][0]), 43)
        self.assertEqual(google["code_challenge_method"], ["S256"])
        self.assertEqual(google["redirect_uri"], [f"{URL}/sign-in/google"])
        browser.sign_in(OWNER, 7)
        sent = next(r for r in self.server.outside.sent if r.url.path.endswith("access_token"))
        self.assertIn(b"code_verifier=", sent.content)

    def test_bad_google_answers_are_refused(self):
        for claims in (
            dict(aud="someone-else"),
            dict(iss="https://evil.example"),
            dict(nonce="other"),
            dict(exp=1),
            dict(sub=None),
        ):
            with self.subTest(claims):
                self.server.outside.claims = claims
                reply = self.server.browser(f"192.0.2.{len(claims) + 50}").sign_in(OWNER, 7, "google")
                self.assertIn("again", reply.headers["location"])
        self.server.outside.claims = {}
        self.server.outside.fail = True
        self.assertIn("again", self.server.browser().sign_in(OWNER, 7, "google").headers["location"])

    def test_google_addresses_count_only_when_verified(self):
        code = self.server.invite(self, OWNER)
        self.server.outside.claims = dict(email_verified=False)
        reply = self.server.browser().sign_in(OWNER, 7, "google", code)
        self.assertIn("refused", reply.headers["location"])

    def test_a_provider_that_is_off_cannot_be_used(self):
        server = Server(self, sign_in__google__enabled="false")
        browser = server.browser()
        self.assertEqual(browser.get("/api/sign-in").json(), {"providers": ["github"]})
        self.assertEqual(browser.post("/api/sign-in", dict(provider="google")).status_code, 400)
        self.assertIn("again", browser.get("/sign-in/google", state="a", code="b").headers["location"])

    def test_tries_are_limited_for_each_address(self):
        browser = self.server.browser()
        codes = [browser.post("/api/sign-in", dict(provider="github")).status_code for _ in range(61)]
        self.assertEqual(codes[-2:], [200, 429])
        other = self.server.browser("198.51.100.1")
        self.assertEqual(other.post("/api/sign-in", dict(provider="github")).status_code, 200)
        self.server.time += 60
        self.assertEqual(browser.post("/api/sign-in", dict(provider="github")).status_code, 200)

    def test_an_ipv6_network_counts_as_one_address(self):
        for last in range(60):
            self.server.browser(f"2001:db8::{last + 1}").post("/api/sign-in", dict(provider="github"))
        reply = self.server.browser("2001:db8::ffff").post("/api/sign-in", dict(provider="github"))
        self.assertEqual(reply.status_code, 429)
        reply = self.server.browser("not-an-address").post("/api/sign-in", dict(provider="github"))
        self.assertEqual(reply.status_code, 200)

    def test_counting_tries_keeps_memory_small(self):
        limit = Limit(5, clock=lambda: 0)
        for number in range(10_100):
            limit.add(str(number))
        self.assertEqual(len(limit.counts), 10_000)
        limit.check("new")
        for _ in range(5):
            limit.add("new")
        with self.assertRaisesRegex(Exception, "Too many"):
            limit.check("new")

    def test_failed_sign_ins_are_recorded(self):
        browser = self.server.browser()
        browser.start()
        browser.get("/sign-in/github", state="wrong", code="code")
        self.assertEqual((self.last().action, self.last().detail), ("session.start", "not confirmed"))
        before = self.last().number
        browser.get("/sign-in/github", state="x", code="code")
        self.assertEqual(self.last().number, before)
        self.server.time += 60
        for number in range(70):
            self.server.browser(f"198.51.100.{number}").get("/sign-in/github", state="x", code="code")
        self.assertEqual(self.last().number, before + 60)

    def test_refusals_from_strangers_are_recorded_without_filling_the_log(self):
        for name, ask in (
            ("wrong address", lambda b: b.request("GET", "/", headers={"Host": "192.0.2.1"})),
            (
                "not from the server's own pages",
                lambda b: b.post("/api/sign-in", {}, Origin="https://evil.test"),
            ),
        ):
            with self.subTest(name):
                self.server.time += 60
                before = self.last().number
                for _ in range(3):
                    self.assertGreaterEqual(ask(self.server.browser()).status_code, 400)
                self.assertEqual((self.last().number, self.last().detail), (before + 1, name))
        self.server.time += 60
        before = self.last().number
        for number in range(70):
            self.server.browser(f"198.51.100.{number}").post("/api/sign-in", {}, Origin="https://evil.test")
        self.assertEqual(self.last().number, before + 60)

    def test_an_unreadable_log_does_not_stop_the_answer(self):
        (self.server.settings.folder / "access.db").chmod(0o644)
        with patch("builtins.print") as printed:
            reply = self.server.browser().post("/api/sign-in", {}, Origin="https://evil.test")
        self.assertEqual(reply.status_code, 400)
        self.assertIn("could not record", printed.call_args.args[0])

    def test_an_invite_code_is_never_stored(self):
        code = self.server.invite(self, OWNER)
        self.server.browser().start(invite=code)
        for file in self.server.settings.folder.glob("access.db*"):
            self.assertNotIn(code.encode(), file.read_bytes())


class Sessions(Web):
    def test_an_owner_needs_a_passkey_for_everything(self):
        browser = self.server.browser()
        browser.sign_in(OWNER, 7, invite=self.server.invite(self, OWNER))
        self.assertTrue(browser.get("/api/session").json()["can_add_passkey"])
        for path in ("/api/projects", "/api/people", "/api/keys", "/api/log"):
            reply = browser.get(path)
            self.assertEqual((reply.status_code, reply.json()["passkey"]), (403, True), path)
        browser.add_passkey(self.device)
        self.assertEqual(browser.get("/api/log").status_code, 200)

    def test_a_new_owner_gets_an_invite_and_makes_a_passkey(self):
        olive = self.owner()
        self.access.add_project(self.terminal, "Alpha")
        self.person("mia", Role.MEMBER, "Alpha", id=9)
        made = olive.post("/api/people", dict(email="mia@example.com", owner=True)).json()
        self.assertIn("/invite#", made["link"])
        mia = self.server.browser()
        mia.sign_in("mia@example.com", 9, invite=made["link"].split("#")[1])
        self.assertEqual(mia.add_passkey(Authenticator()).status_code, 200)
        self.assertEqual(mia.get("/api/log").status_code, 200)

    def test_a_manager_cannot_tell_who_owns_the_server(self):
        self.access.add_project(self.terminal, "Alpha")
        mona = self.person("mona", Role.MANAGER, "Alpha")
        self.person("mia", Role.MEMBER, "Alpha")
        self.access.drop_role(self.terminal, "mia@example.com", "Alpha")
        found = []
        for email in (OWNER, "mia@example.com"):
            added = mona.post("/api/people", dict(email=email, project="Alpha", role="client"))
            shown = [row for row in mona.get("/api/people").json()["people"] if row["email"] == email]
            invited = mona.post("/api/people/invite", dict(email=email))
            text = invited.text.replace(email, "them")
            found.append((added.status_code, added.json(), shown[0]["owner"], invited.status_code, text))
        self.assertEqual(found[0], found[1])
        self.assertEqual((found[0][0], found[0][2], found[0][3]), (200, False, 403))
        for email in (OWNER, "mia@example.com", "new@example.com"):
            wrong = mona.post(
                "/api/people", dict(email=email, project="Alpha", role="client", name="x" * 200)
            )
            self.assertEqual(wrong.status_code, 400, email)
        key, secret = self.access.add_key(self.terminal, "laptop", ["Alpha"])
        self.assertEqual(
            mona.post("/api/people/remove", dict(email=OWNER, project="Alpha")).status_code, 200
        )
        self.assertEqual(
            self.access.permit(self.access.use_key(secret), Action.READ, "Alpha").name, "Alpha"
        )
        self.access.add_project(self.terminal, "Beta")
        self.assertIn("Beta", [place.name for place in self.access.projects(self.terminal)])
        self.assertTrue([row for row in self.access.people(self.terminal) if row.person.owner])

    def test_a_shorter_confirmation_also_covers_new_passkeys(self):
        self.server = Server(self, security__confirm_minutes="1")
        self.access = self.server.access(self)
        self.terminal = self.access.act_as(OWNER)
        browser = self.owner()
        self.server.time += 61
        self.assertEqual(browser.post("/api/passkey/offer").status_code, 403)

    def test_changes_need_a_recent_passkey(self):
        browser = self.owner()
        self.server.time += 301
        reply = browser.post("/api/projects", dict(name="Alpha"))
        self.assertEqual((reply.status_code, reply.json()["passkey"]), (403, True))
        self.assertEqual(browser.get("/api/projects").status_code, 200)
        self.assertEqual(browser.confirm(self.device).status_code, 200)
        self.assertEqual(browser.post("/api/projects", dict(name="Alpha")).status_code, 200)

    def test_a_stolen_account_cannot_add_a_passkey(self):
        self.owner()
        thief = self.server.browser("198.51.100.9")
        thief.sign_in(OWNER, 7)
        self.assertFalse(thief.get("/api/session").json()["can_add_passkey"])
        self.assertEqual(thief.post("/api/passkey/offer").status_code, 403)
        self.assertEqual(thief.confirm(Authenticator()).status_code, 403)
        self.assertTrue(thief.get("/api/projects").json()["passkey"])

    def test_passkeys_are_checked(self):
        browser = self.owner()
        self.assertEqual(browser.confirm(Authenticator()).status_code, 403)
        self.device.verified = False
        self.assertEqual(browser.confirm(self.device).status_code, 403, "the device must verify the person")
        self.device.verified = True
        self.device.count = 0
        self.assertEqual(
            browser.confirm(self.device).status_code, 403, "a copied passkey repeats its count"
        )
        self.device.count = 10
        asked = browser.post("/api/passkey/ask").json()
        answer = dict(step=asked["step"], credential=self.device.get(asked["options"]))
        self.assertEqual(browser.post("/api/passkey/use", answer).status_code, 200)
        self.assertEqual(browser.post("/api/passkey/use", answer).status_code, 400, "a step works once")
        evil = Authenticator("https://evil.example")
        self.assertEqual(browser.add_passkey(evil).status_code, 403)

    def test_a_post_quantum_passkey_comes_first(self):
        browser = self.owner()
        offered = [
            each["alg"] for each in browser.post("/api/passkey/offer").json()["options"]["pubKeyCredParams"]
        ]
        self.assertEqual(offered[:3], [-49, -50, -48])
        self.assertIn(-7, offered, "other devices still work")
        device = Authenticator(quantum=True)
        self.assertEqual(browser.add_passkey(device, "New phone").status_code, 200)
        self.assertEqual(browser.confirm(device).status_code, 200)
        self.assertEqual(browser.confirm(self.device).status_code, 200)
        kinds = {
            each["name"]: each["post_quantum"] for each in browser.get("/api/session").json()["passkeys"]
        }
        self.assertEqual(kinds.pop("New phone"), True)
        self.assertEqual(list(kinds.values()), [False])
        other = Authenticator(quantum=True)
        device.key = other.key
        self.assertEqual(browser.confirm(device).status_code, 403, "another key's signature is refused")

    def test_a_server_can_insist_on_post_quantum_passkeys(self):
        browser, device = self.owner(), Authenticator(quantum=True)
        asked = browser.post("/api/passkey/ask").json()
        now = self.server.settings
        now = replace(now, values={**now.values, "passkeys.post_quantum": "require"})
        self.server.site = Site(
            now, clock=lambda: self.server.time, transport=self.server.outside.transport
        )
        with redirect_stdout(StringIO()) as output:
            serve.insist(now)
        self.assertIn("No owner has a post-quantum passkey", output.getvalue())
        self.assertEqual(
            browser.get("/api/session").status_code, 401, "it may have used an ordinary passkey"
        )
        browser.sign_in(OWNER, 7)
        self.assertFalse(browser.get("/api/session").json()["passkeys"][0]["accepted"])
        old = dict(step=asked["step"], credential=self.device.get(asked["options"]))
        self.assertEqual(browser.post("/api/passkey/use", old).status_code, 403)
        refused = browser.post("/api/passkey/ask")
        self.assertEqual(refused.status_code, 400)
        self.assertIn("ordinary one", refused.json()["error"])
        browser.sign_in(OWNER, 7, invite=self.server.invite(self, OWNER))
        self.assertEqual(browser.add_passkey(self.device).status_code, 403, "an ordinary one is not saved")
        self.assertEqual(browser.add_passkey(device).status_code, 200)
        self.assertEqual(browser.confirm(device).status_code, 200)
        with redirect_stdout(StringIO()) as output:
            serve.insist(now)
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(browser.get("/api/projects").status_code, 200, "a post-quantum session continues")

    def test_a_damaged_passkey_hides_nothing(self):
        browser = self.owner()
        damaged = (b"", b"\x00", b"\xa0", b"\x81\x01", bytes(40), b"\xa2\x01\x07\x03\x38")
        with closing(SqliteStore(self.server.settings.folder / "access.db")) as store, store.transaction():
            person = store.person_by_email(OWNER).id
            for number, key in enumerate(damaged):
                store.add_passkey(Passkey(f"bad{number}", person, key, 0, "Bad", 1))
        kinds = [each["post_quantum"] for each in browser.get("/api/session").json()["passkeys"]]
        self.assertEqual(kinds, [False] * 7)
        self.assertEqual(browser.confirm(self.device).status_code, 200)

    def test_a_passkey_step_belongs_to_its_session(self):
        first = self.owner()
        second = self.server.browser()
        second.sign_in(OWNER, 7)
        asked = first.post("/api/passkey/ask").json()
        answer = dict(step=asked["step"], credential=self.device.get(asked["options"]))
        self.assertEqual(second.post("/api/passkey/use", answer).status_code, 403)
        offer = first.post("/api/passkey/offer").json()
        made = dict(step=offer["step"], name="Key", credential=Authenticator().create(offer["options"]))
        self.assertEqual(second.post("/api/passkey/add", made).status_code, 403)

    def test_more_passkeys_need_a_recent_one_and_have_a_limit(self):
        browser = self.owner()
        for number in range(9):
            self.assertEqual(browser.add_passkey(Authenticator(), f"Key {number}").status_code, 200)
        self.assertIn("up to 10", browser.post("/api/passkey/offer").json()["error"])
        self.server.time += 601
        self.assertEqual(browser.post("/api/passkey/offer").status_code, 403)

    def test_sessions_end(self):
        self.access.add_project(self.terminal, "Alpha")
        mia = self.person("mia", Role.MEMBER, "Alpha")
        for _ in range(13):
            self.server.time += 11 * 3600
            self.assertEqual(mia.get("/api/projects").status_code, 200)
        self.server.time += DAY + 3600
        self.assertEqual(mia.get("/api/projects").status_code, 401, "seven days at most")
        self.assertFalse(mia.cookies.get("__Host-dailies"))
        mia.sign_in("mia@example.com", sum(b"mia"))
        self.server.time += 12 * 3600
        self.assertEqual(mia.get("/api/projects").status_code, 401, "twelve idle hours at most")
        # An old cookie does not get in the way.
        self.assertEqual(mia.sign_in("mia@example.com", sum(b"mia")).headers["location"], "/sign-in")

    def test_signing_in_again_ends_the_earlier_session(self):
        self.access.add_project(self.terminal, "Alpha")
        mia = self.person("mia", Role.MEMBER, "Alpha")
        old = mia.cookies.get("__Host-dailies")
        mia.sign_in("mia@example.com", sum(b"mia"))
        self.assertNotEqual(old, mia.cookies.get("__Host-dailies"))
        mia.cookies.set("__Host-dailies", old, domain="dailies.test", path="/")
        copy = self.server.browser()
        copy.cookies.set("__Host-dailies", old)
        self.assertEqual(copy.get("/api/session").status_code, 401)

    def test_removal_and_sign_out_work_at_once(self):
        self.access.add_project(self.terminal, "Alpha")
        mia, max_ = self.person("mia", Role.MEMBER, "Alpha"), self.person("maxi", Role.MEMBER, "Alpha")
        self.access.sign_out(self.terminal, "mia@example.com")
        self.assertEqual(mia.get("/api/session").status_code, 401)
        self.access.remove_person(self.terminal, "maxi@example.com")
        self.assertEqual(max_.get("/api/projects").status_code, 401)
        self.assertIn("refused", max_.sign_in("maxi@example.com", sum(b"maxi")).headers["location"])
        owner = self.owner()
        self.assertEqual(owner.post("/api/sign-out").status_code, 200)
        self.assertEqual(owner.get("/api/session").status_code, 401)
        self.assertEqual(owner.post("/api/sign-out").status_code, 401)

    def test_a_session_removed_during_a_request_is_refused(self):
        browser = self.owner()
        original = type(self.server.site)._run

        def race(site, request, work, entering):
            def late(desk):
                desk.sign_in.store.drop_sessions(desk.caller.person)
                return work(desk)

            return original(site, request, late, entering)

        offer = browser.post("/api/passkey/offer").json()
        asked = browser.post("/api/passkey/ask").json()
        cookies = dict(browser.cookies)
        for path, body in (
            ("/api/projects", dict(name="A")),
            ("/api/passkey/offer", {}),
            (
                "/api/passkey/add",
                dict(step=offer["step"], name="K", credential=self.device.create(offer["options"])),
            ),
            ("/api/passkey/use", dict(step=asked["step"], credential=self.device.get(asked["options"]))),
        ):
            with self.subTest(path), patch.object(type(self.server.site), "_run", race):
                browser.cookies.update(cookies)
                self.assertIn(browser.post(path, body).status_code, (401, 403))

    def test_a_session_that_just_ended_can_do_nothing(self):
        browser = self.owner()
        sign_in = SignIn(self.access)
        real = sign_in.resume(browser.cookies.get("__Host-dailies"))
        gone = replace(real, session="gone")
        for work in (
            lambda: sign_in.state(gone),
            lambda: sign_in.check_may_add(gone),
            lambda: sign_in.confirm(gone, "id", 1),
        ):
            with self.assertRaises(SignedOut):
                work()
        with self.assertRaisesRegex(Refused, "does not work here"):
            sign_in.confirm(real, "unknown", 1)
        self.server.time += 600
        session = self.access.store.session(real.session)
        with patch.object(self.access.store, "session", side_effect=[session, None]):
            sign_in.resume(browser.cookies.get("__Host-dailies"))
        self.assertEqual(self.access.store.session(real.session).seen, session.seen)

    def test_a_new_owner_signs_in_again(self):
        self.access.add_project(self.terminal, "Alpha")
        mia = self.person("mia", Role.MEMBER, "Alpha")
        self.access.add_owner(self.terminal, "mia@example.com")
        self.assertEqual(mia.get("/api/projects").status_code, 401)

    def test_secrets_are_stored_only_as_digests(self):
        browser = self.owner()
        code = self.server.invite(self, OWNER)
        secret = browser.cookies.get("__Host-dailies")
        raw = b"".join(p.read_bytes() for p in self.server.settings.folder.glob("access.db*"))
        for word in (code, secret):
            self.assertNotIn(word.encode(), raw)


class Requests(Web):
    def test_only_our_own_pages_can_change_anything(self):
        browser = self.owner()
        for headers in (
            {"Origin": "https://evil.example"},
            {"X_Dailies": ""},
            {"Content_Type": "text/plain"},
        ):
            for path in [*CHANGES, "/api/sign-in", "/api/sign-out"]:
                with self.subTest(path=path, headers=headers):
                    self.assertEqual(browser.post(path, dict(name="Alpha"), **headers).status_code, 400)
        self.assertEqual(browser.get("/api/projects").json(), {"projects": [], "client": False})
        for method, path in (("GET", "/api/people/remove"), ("PUT", "/api/projects"), ("GET", "/nothing")):
            self.assertEqual(browser.request(method, path).status_code, 404)

    def test_every_request_needs_a_session(self):
        stranger = self.server.browser()
        for path in [*READS, "/api/work"]:
            self.assertEqual(stranger.get(path).status_code, 401, path)
        body = dict(step="x", credential={}, name="x", email="a@b.co", id="x", projects=["x"], project="x")
        body |= dict(issue="x", task="x", action="x", text="x", draft="x", role="member")
        for path in CHANGES:
            self.assertEqual(stranger.post(path, body).status_code, 401, path)

    def test_headers_protect_every_answer(self):
        browser = self.server.browser()
        for path in [*FILES, "/api/session", "/nothing"]:
            headers = browser.get(path).headers
            self.assertIn("default-src 'none'", headers["content-security-policy"], path)
            self.assertNotIn("unsafe", headers["content-security-policy"])
            self.assertEqual(headers["x-content-type-options"], "nosniff")
            self.assertEqual(headers["cache-control"], "no-store")
            self.assertNotIn("access-control-allow-origin", headers)
            self.assertNotIn("strict-transport-security", headers)
        reply = browser.request("GET", "/", headers={"Host": "evil.example"})
        self.assertEqual(reply.status_code, 421)
        reply = browser.post("/api/sign-in", dict(provider="github"))
        for part in ("__Host-", "HttpOnly", "Secure", "SameSite=lax", "Path=/"):
            self.assertIn(part, reply.headers["set-cookie"])

    def test_pages_have_no_inline_code(self):
        for name, _ in FILES.values():
            if name.endswith(".html"):
                page = (Path("dailies/static") / name).read_text()
                self.assertNotRegex(page, r"<script(?! (?:defer )?src=)|<style|\son\w+=|\sstyle=", name)
        self.assertNotIn("innerHTML", Path("dailies/static/server.js").read_text())

    def test_a_removal_asks_in_the_dialog_and_ignores_a_double_click(self):
        script = Path("dailies/static/server.js").read_text()
        for label in ("Remove from ${person.project}", "Remove from everything"):
            self.assertIn(label, script)
        self.assertIn("await confirmFirst(", script)
        self.assertNotIn("let sure", script)
        self.assertIn(
            "event.detail > 1 || performance.now() - since < 500",
            Path("dailies/static/shared.js").read_text(),
        )

    def test_large_and_broken_bodies_are_refused(self):
        browser = self.server.browser()
        headers = {"Origin": URL, "X-Dailies": "1", "Content-Type": "application/json"}
        for content in (b"x" * 70_000, b"{", b"[]", b"\xff", b"[" * 60_000):
            reply = browser.request("POST", "/api/projects", content=content, headers=headers)
            self.assertEqual(reply.status_code, 400)

    def test_a_browser_that_goes_away_is_ignored(self):
        sent = []

        async def receive():
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        names = {
            "host": "dailies.test",
            "origin": URL,
            "x-dailies": "1",
            "content-type": "application/json",
        }
        scope = dict(type="http", method="POST", path="/api/projects", raw_path=b"/api/projects")
        scope |= dict(
            query_string=b"", root_path="", scheme="https", http_version="1.1", client=("192.0.2.1", 1)
        )
        scope["headers"] = [(name.encode(), value.encode()) for name, value in names.items()]
        asyncio.run(self.server.site(scope, receive, send))
        self.assertEqual(sent[0]["status"], 400)

    def test_browsers_remember_to_use_tls_with_a_real_certificate(self):
        self.server.site.settings = replace(self.server.settings, certificate=Path("c.pem"))
        reply = self.server.browser().get("/sign-in")
        self.assertIn("max-age=31536000", reply.headers["strict-transport-security"])

    def test_unexpected_problems_say_nothing(self):
        browser = self.owner()
        with (
            patch("dailies.server.access.Access.rights", side_effect=RuntimeError("private words")),
            patch("builtins.print") as printed,
        ):
            reply = browser.get("/api/projects")
        self.assertEqual(reply.status_code, 500)
        self.assertNotIn("private", reply.text + str(printed.call_args))
        with patch("dailies.server.access.Access.rights", side_effect=ValueError("private words")):
            self.assertEqual(browser.get("/api/projects").json(), {"error": "Unexpected input."})
        (self.server.settings.folder / "access.db").chmod(0o644)
        self.assertEqual(browser.get("/api/projects").status_code, 503)

    def test_many_refusals_are_slowed_down(self):
        self.access.add_project(self.terminal, "Alpha")
        mia = self.person("mia", Role.MEMBER, "Alpha")
        codes = [mia.get("/api/issues", project=f"Guess {n}").status_code for n in range(31)]
        self.assertEqual(codes[-2:], [403, 429])
        entries = self.access.log(self.terminal, 100, refused=True)[0]
        self.assertEqual([entry.detail for entry in entries[-2:]], ["unknown project", "too many tries"])
        self.assertEqual(len(entries), 31)

    def test_strangers_cannot_block_people_behind_the_same_address(self):
        self.server = Server(self, limits__refusals="5")
        self.access = self.server.access(self)
        self.terminal = self.access.act_as(OWNER)
        self.access.add_project(self.terminal, "Alpha")
        mia = self.person("mia", Role.MEMBER, "Alpha")
        for number in range(5):
            reply = self.server.browser(mia.address).sign_in(f"x{number}@example.com", 500 + number)
        self.assertIn("problem=", reply.headers["location"])
        self.assertEqual(self.server.browser(mia.address).post("/api/sign-in", {}).status_code, 429)
        self.assertEqual(mia.get("/api/projects").status_code, 200)

    def test_one_person_cannot_block_others_behind_the_same_address(self):
        self.access.add_project(self.terminal, "Alpha")
        mia, max_ = self.person("mia", Role.MEMBER, "Alpha"), self.person("max", Role.MEMBER, "Alpha", id=5)
        self.assertEqual(mia.address, max_.address)
        for number in range(31):
            mia.get("/api/issues", project=f"Guess {number}")
        self.assertEqual(max_.get("/api/projects").status_code, 200)
        self.assertEqual(self.server.browser(mia.address).get("/sign-in").status_code, 200)

    def test_the_whole_app_ignores_other_protocols(self):
        browser = self.server.browser()

        async def nothing(*_):
            raise AssertionError("no answer expected")

        asyncio.run(self.server.site({"type": "websocket"}, nothing, nothing))
        self.assertEqual(browser.get("/api/sign-in").status_code, 200)


class Work(Web):
    def setUp(self):
        super().setUp()
        self.olive = self.owner()
        for name in ("Alpha", "Beta"):
            self.assertEqual(self.olive.post("/api/projects", dict(name=name)).json(), {"name": name})
        self.mia = self.person("mia", Role.MEMBER, "Alpha")
        self.lead = self.person("leada", Role.MANAGER, "Alpha")
        self.client = self.person("clients", Role.CLIENT, "Alpha")
        from dailies.server.sqlite_projects import Projects

        self.projects = Projects(self.access, self.server.settings.folder)
        for project, key in (("Alpha", "A-1"), ("Beta", "B-1")):
            self.projects.call(
                self.terminal, project, "create_issue", dict(key=key, title=f"{project} secret plan")
            )
            self.projects.call(self.terminal, project, "add_tasks", dict(issue=key, tasks=["One", "Two"]))

    def test_a_member_works_on_their_project_only(self):
        mia = self.mia
        self.assertEqual(
            mia.get("/api/projects").json()["projects"],
            [dict(name="Alpha", can=["change", "client-view", "read", "report"])],
        )
        self.assertEqual(mia.get("/api/issues", project="Alpha", query="secret").json()["total"], 1)
        task = dict(project="Alpha", issue="A-1", task="1", action="start")
        self.assertEqual(mia.post("/api/task", task).status_code, 200)
        note = dict(project="Alpha", issue="A-1", text="Looks good", id=str(uuid.uuid4()))
        self.assertEqual(mia.post("/api/note", note).status_code, 200)
        self.assertEqual(mia.post("/api/note", note).status_code, 200)
        found = mia.get("/api/issue", project="Alpha", issue="A-1").json()
        self.assertEqual([n["text"] for n in found["recent"]].count("Looks good"), 1)
        report = mia.get("/api/work").json()
        self.assertEqual((report["project"], report["projects"]), (None, ["Alpha"]))
        self.assertNotIn("Beta", json.dumps(report))
        tag = mia.get("/api/work").headers["etag"]
        self.assertEqual(mia.request("GET", "/api/work", headers={"If-None-Match": tag}).status_code, 304)
        self.assertEqual(mia.get("/api/work", since="nonsense").status_code, 400)

    def test_the_lanes_on_the_now_page_can_be_filtered_and_paged(self):
        self.mia.post("/api/task", dict(project="Alpha", issue="A-1", task="1", action="start"))
        for who in ("quiet", "agents", ""):
            self.assertEqual(self.mia.get("/api/work", who=who).json()["day"]["who"], who)
        self.assertEqual(self.mia.get("/api/work", lanes="100").json()["day"]["more"]["shown"], 100)
        self.assertEqual(self.mia.get("/api/work", who="nobody").status_code, 400)

    def test_issues_can_be_filtered_by_status(self):
        self.projects.call(self.terminal, "Alpha", "create_issue", dict(key="A-2", title="Over"))
        self.mia.post("/api/task", dict(project="Alpha", issue="A-1", task="1", action="start"))
        for status, keys in (("in-progress", ["A-1"]), ("planning", ["A-2"]), ("", ["A-1", "A-2"])):
            found = self.mia.get("/api/issues", project="Alpha", status=status).json()
            self.assertEqual([issue["key"] for issue in found["issues"]], keys, status)
        self.assertEqual(self.mia.get("/api/issues", project="Alpha", status="odd").status_code, 400)

    def test_an_owner_confirms_before_changing_work(self):
        self.olive.confirm(self.device)
        self.server.time += 301
        task = dict(project="Alpha", issue="A-1", task="1", action="start")
        note = dict(project="Alpha", issue="A-1", text="Mine", id=str(uuid.uuid4()))
        plan = dict(project="Alpha", draft="x")
        for path, body in (("task", task), ("note", note), ("plan/approve", plan)):
            reply = self.olive.post(f"/api/{path}", body)
            self.assertEqual((reply.status_code, reply.json().get("passkey")), (403, True), path)
        self.assertEqual(self.olive.get("/api/issue", project="Alpha", issue="A-1").status_code, 200)
        self.olive.confirm(self.device)
        self.assertEqual(self.olive.post("/api/task", task).status_code, 200)

    def test_another_project_looks_like_no_project(self):
        for path, body in (
            ("/api/issues", dict(project="Beta")),
            ("/api/issue", dict(project="Beta", issue="B-1")),
            ("/api/plan", dict(project="Beta")),
            ("/api/work", dict(project="Beta")),
        ):
            real, none = self.mia.get(path, **body), self.mia.get(path, **body | dict(project="Nope"))
            self.assertEqual(real.status_code, 403)
            self.assertEqual(real.text.replace("Beta", "Nope"), none.text)
        self.assertEqual(self.mia.get("/api/issue", project="Alpha", issue="B-1").status_code, 400)

    def test_a_new_project_is_empty_instead_of_wrong(self):
        self.olive.confirm(self.device)
        self.olive.post("/api/projects", dict(name="Aardvark"))
        report = self.olive.get("/api/work").json()
        self.assertEqual((report["empty"], report["project"]), (False, None))
        self.assertEqual(report["projects"], ["Aardvark", "Alpha", "Beta"])
        chosen = self.olive.get("/api/work", project="Aardvark").json()
        self.assertEqual((chosen["empty"], chosen["project"]), (True, "Aardvark"))

    def test_a_client_sees_no_work_yet(self):
        for path in ("/api/projects", "/api/work"):
            self.assertEqual(self.client.get(path).json(), {"projects": [], "client": True})
        for path in ("/api/issues", "/api/plan"):
            self.assertEqual(self.client.get(path, project="Alpha").status_code, 403)

    def test_a_manager_approves_a_plan(self):
        self.assertIsNone(self.mia.get("/api/plan", project="Alpha").json()["current"])
        goal = dict(id="launch", name="Launch", goal="Ready", tasks={"A-1": [1]})
        self.projects.draft_plan(
            self.terminal, "Alpha", dict(version=1, project="Alpha", milestones=[goal])
        )
        self.assertEqual(self.mia.get("/api/plan", project="Alpha").json()["draft"]["draft"], "v1")
        approve = dict(project="Alpha", draft="v1")
        self.assertEqual(self.mia.post("/api/plan/approve", approve).status_code, 403)
        self.assertEqual(self.lead.post("/api/plan/approve", approve).status_code, 200)
        self.assertEqual(self.mia.get("/api/plan", project="Alpha").json()["current"]["approved"], "v1")

    def test_people(self):
        olive, lead = self.olive, self.lead
        add = dict(email="new@example.com", name="New", project="Alpha", role="member")
        self.assertEqual(lead.post("/api/people", add).json(), {"changed": True})
        link = lead.post("/api/people/invite", dict(email="new@example.com")).json()["link"]
        self.assertTrue(link.startswith(f"{URL}/invite#"))
        new = self.server.browser("198.51.100.7")
        self.assertEqual(
            new.sign_in("new@example.com", 70, invite=link.split("#")[1]).headers["location"], "/sign-in"
        )
        # A manager cannot take over somebody who already signed in, an owner, a manager or a stranger.
        for email in ("new@example.com", OWNER, "leada@example.com", "nobody@example.com"):
            self.assertEqual(lead.post("/api/people/invite", dict(email=email)).status_code, 403, email)
        self.access.set_role(self.terminal, "both@example.com", "Alpha", Role.MEMBER)
        self.access.set_role(self.terminal, "both@example.com", "Beta", Role.MEMBER)
        self.assertEqual(lead.post("/api/people/invite", dict(email="both@example.com")).status_code, 403)
        self.assertEqual(lead.post("/api/people", add | dict(role="manager")).status_code, 403)
        self.assertEqual(lead.post("/api/people", add | dict(role="king")).status_code, 400)
        self.assertNotIn("Beta", lead.get("/api/people").text)
        self.assertIn("Beta", olive.get("/api/people").text)
        self.assertEqual(
            lead.post("/api/people/remove", dict(email="new@example.com", project="Alpha")).status_code, 200
        )
        self.assertEqual(new.get("/api/projects").json(), {"projects": [], "client": False})
        self.assertEqual(lead.post("/api/people/sign-out", dict(email="mia@example.com")).status_code, 403)
        self.assertEqual(olive.post("/api/people/sign-out", dict(email="mia@example.com")).status_code, 200)
        self.assertEqual(self.mia.get("/api/projects").status_code, 401)
        self.assertEqual(
            olive.post("/api/people/remove", dict(email="new@example.com", everywhere=True)).status_code,
            200,
        )
        made = olive.post("/api/people", dict(email="two@example.com", owner=True)).json()
        self.assertEqual((made["changed"], "/invite#" in made["link"]), (True, True))

    def test_keys(self):
        made = self.mia.post("/api/keys", dict(name="laptop", projects=["Alpha"], days=5)).json()
        self.assertEqual(made["expires"], int(self.server.time) + 5 * DAY)
        usual = self.mia.post("/api/keys", dict(name="usual", projects=["Alpha"], read_only=True)).json()
        self.assertEqual(usual["expires"], int(self.server.time) + 30 * DAY)
        self.assertEqual(self.mia.post("/api/keys", dict(name="x", projects=["Beta"])).status_code, 403)
        for body in (
            dict(projects="Alpha"),
            dict(projects=["Alpha"], days="5"),
            dict(projects=["Alpha"], days=400),
        ):
            self.assertEqual(self.mia.post("/api/keys", dict(name="x") | body).status_code, 400)
        listed = self.mia.get("/api/keys")
        self.assertNotIn(made["secret"], listed.text)
        self.assertEqual({key["name"] for key in listed.json()["keys"]}, {"laptop", "usual"})
        self.assertFalse(self.olive.get("/api/keys").json()["keys"][0]["mine"])
        self.assertEqual(
            self.mia.post("/api/keys/remove", dict(id=made["id"])).json(), {"removed": made["id"]}
        )

    def test_the_log_is_for_owners(self):
        self.assertEqual(self.mia.get("/api/log").status_code, 403)
        log = self.olive.get("/api/log").json()
        self.assertEqual(log["entries"][0]["action"], "log.read")
        actions = {entry["action"] for entry in log["entries"]}
        self.assertLessEqual({"session.start", "account.link", "passkey.add", "role.set"}, actions)
        self.assertLessEqual(actions, log["words"].keys())
        older = self.olive.get("/api/log", before=str(log["entries"][0]["number"])).json()["entries"]
        self.assertEqual(older, log["entries"][1:])
        refused = self.olive.get("/api/log", refused="1").json()["entries"]
        self.assertEqual({entry["outcome"] for entry in refused}, {"refused"})

    def test_assistants_can_be_turned_off(self):
        server = Server(self, features__assistants="false")
        access = server.access(self)
        access.add_project(access.act_as(OWNER), "Alpha")
        access.set_role(access.act_as(OWNER), "mia@example.com", "Alpha", Role.MEMBER)
        mia = server.browser()
        mia.sign_in("mia@example.com", 5, invite=server.invite(self, "mia@example.com"))
        reply = mia.post("/api/keys", dict(name="x", projects=["Alpha"]))
        self.assertIn("turned off", reply.json()["error"])

    def test_wrong_input_is_explained(self):
        for path in ("/api/issues", "/api/issue"):
            self.assertEqual(self.mia.get(path, project="Alpha", issue="A-1", offset="-1").status_code, 400)
        self.assertIn("Send name", self.olive.post("/api/projects", dict(name=5)).json()["error"])


if __name__ == "__main__":
    unittest.main()
