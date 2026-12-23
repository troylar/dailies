"""The settings file, TLS, the server process and the commands that use them."""

import contextlib
import http.client
import json
import os
import re
import socket
import ssl
import stat
import tempfile
import threading
import time
import tomllib
import unittest
from contextlib import closing, contextmanager, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

try:
    import uvicorn

    from tests.server_kit import OWNER, Server
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import mldsa

from dailies import server_wire
from dailies.server import cli, serve, settings, tls
from dailies.server.access import Access
from dailies.server.sqlite_store import SqliteStore
from dailies.server.store import StoreError
from dailies.tracker import Error


class SettingsFile(unittest.TestCase):
    def setUp(self):
        self.server = Server(self)
        self.file = self.server.home / "settings.toml"
        self.text = self.file.read_text()

    def load(self, extra: str = "", **environment: str) -> settings.Settings:
        self.file.write_text(self.text + extra)
        return settings.load(self.file, environment)

    def refuses(self, message: str, extra: str = "", **environment: str) -> None:
        with self.assertRaisesRegex(Error, message):
            self.load(extra, **environment)

    def test_the_starter_file_shows_every_setting_and_its_default(self):
        text = settings.starter()
        everything = settings.flat(tomllib.loads(re.sub(r"(?m)^# ([a-z0-9_]+ = )", r"\1", text)))
        self.assertEqual(everything.keys(), settings.BY_NAME.keys())
        for name, value in everything.items():
            setting = settings.BY_NAME[name]
            setting.check(value)
            if setting.default is not None:
                self.assertEqual(value, setting.default)
        active = settings.flat(tomllib.loads(text))
        self.assertEqual(active.keys(), {s.name for s in settings.SETTINGS if s.required})

    def test_the_handbook_lists_every_setting(self):
        page = (Path(__file__).parent.parent / "docs/server-settings.md").read_text()
        fix = "Run: python -c 'from dailies.server import settings; print(settings.reference(), end=str())'"
        self.assertEqual(page, settings.reference(), fix)

    def test_defaults_are_safe(self):
        chosen = settings.SETTINGS
        defaults = {setting.name: setting.default for setting in chosen}
        self.assertEqual(defaults["address.listen"], "127.0.0.1")
        self.assertEqual(defaults["security.level"], "standard")
        self.assertFalse(defaults["sign_in.google.enabled"] or defaults["sign_in.github.enabled"])

    def test_every_setting_can_come_from_the_environment(self):
        chosen = self.load(
            DAILIES_SERVER_SET_KEYS_DAYS="7",
            DAILIES_SERVER_SET_FEATURES_CLIENTS="false",
            DAILIES_SERVER_SET_SECURITY_LEVEL="strict",
        )
        self.assertEqual((chosen.rules.key_days, chosen["features.clients"]), (7, False))
        self.assertEqual(chosen["security.level"], "strict")
        self.refuses("Unknown setting: DAILIES_SERVER_SET_NOPE", DAILIES_SERVER_SET_NOPE="1")
        self.refuses("Use a number", DAILIES_SERVER_SET_KEYS_DAYS="many")
        self.refuses("true or false", DAILIES_SERVER_SET_FEATURES_CLIENTS="yes")

    def test_wrong_settings_stop_the_server(self):
        self.refuses("Unknown setting: log.dayz", "[log]\ndayz = 3\n")
        self.refuses("Use 30 to 3650 in log.days", "[log]\ndays = 3\n")
        self.refuses("must be a whole number", '[log]\ndays = "90"\n')
        self.refuses("must be a whole number", "[log]\ndays = true\n")
        self.refuses("Use compatible, standard, strict", '[security]\nlevel = "none"\n')
        self.refuses("keys.days cannot be more", "[keys]\ndays = 30\nmost_days = 10\n")
        self.refuses("not valid TOML", "[")
        self.refuses("IP address in address.listen", DAILIES_SERVER_SET_ADDRESS_LISTEN="localhost")
        self.refuses("Set both", DAILIES_SERVER_SET_ADDRESS_CERTIFICATE="a.pem")
        self.refuses(
            "Turn on Google or GitHub",
            DAILIES_SERVER_SET_SIGN_IN_GOOGLE_ENABLED="false",
            DAILIES_SERVER_SET_SIGN_IN_GITHUB_ENABLED="false",
        )
        self.refuses("Set sign_in.google.client_id", DAILIES_SERVER_SET_SIGN_IN_GOOGLE_CLIENT_ID="")
        self.text = ""
        self.refuses("Set address.owner")
        with self.assertRaisesRegex(Error, "Cannot read the settings file"):
            settings.load(self.file.with_name("missing.toml"), {})

    def test_the_address(self):
        for url, shown in (
            ("https://dailies.example.com/", "https://dailies.example.com"),
            ("https://dailies.example.com:443", "https://dailies.example.com"),
            ("https://dailies.example.com:8443", "https://dailies.example.com:8443"),
        ):
            self.assertEqual(settings.checked_url(url), (shown, "dailies.example.com"))
        for url in (
            "http://dailies.example.com",
            "https://dailies.example.com/path",
            "https://user@dailies.example.com",
            "https://Dailies.example.com",
            "https://dailies.example.com?x",
            "https://10.0.0.1",
            "https://[::1]",
            "https://[",
            "https://a.example:99999",
            "dailies",
        ):
            with self.subTest(url), self.assertRaises(Error):
                settings.checked_url(url)

    def test_secrets_stay_in_private_files(self):
        self.assertNotIn("github-secret", repr(self.load()))
        secret = self.server.home / "secrets" / "github"
        for content, mode, message in (
            ("ok", 0o644, "Other accounts can read"),
            ("", 0o600, "must hold one secret"),
            ("a\nb", 0o600, "must hold one secret"),
            ("x" * 5000, 0o600, "must hold one secret"),
        ):
            secret.write_text(content)
            secret.chmod(mode)
            self.refuses(message)
        secret.unlink()
        self.refuses("Cannot read the file")
        secret.mkdir(0o700)
        self.refuses("must name a file")

    def test_the_file_decides_how_long_the_log_is_kept(self):
        with closing(SqliteStore(self.server.settings.folder / "access.db")) as store:
            rules = self.load("[log]\ndays = 60\n").rules
            access = Access(store, via="test", rules=rules)
            self.assertEqual(access.log_days(), 60)
            with self.assertRaisesRegex(Error, "settings file decides"):
                access.keep_log(access.act_as(None), 90)


class Tls(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_a_certificate_of_our_own(self):
        certificate, key = tls.self_signed(self.folder, "dailies.test")
        self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)
        first = certificate.read_bytes()
        tls.self_signed(self.folder, "dailies.test")
        self.assertEqual(certificate.read_bytes(), first)
        tls.self_signed(self.folder, "other.test")
        self.assertNotEqual(certificate.read_bytes(), first)

    def test_a_post_quantum_certificate_of_our_own(self):
        path, key = tls.self_signed(self.folder, "dailies.test", tls.QUANTUM, 40)
        self.assertEqual((path.name, stat.S_IMODE(key.stat().st_mode)), ("quantum.crt", 0o600))
        made = x509.load_pem_x509_certificate(path.read_bytes())
        self.assertIsInstance(made.public_key(), mldsa.MLDSA65PublicKey)
        self.assertEqual((made.not_valid_after_utc - made.not_valid_before_utc).days, 40)
        made.verify_directly_issued_by(made)

    def test_a_certificate_without_a_name_is_explained(self):
        with tempfile.TemporaryDirectory() as home:
            folder = Path(home)
            tls.self_signed(folder, "a.test")
            missing = x509.ExtensionNotFound("none", x509.SubjectAlternativeName.oid)
            with patch.object(x509.Extensions, "get_extension_for_class", side_effect=missing):
                with self.assertRaisesRegex(Error, "was not made by this server"):
                    tls.self_signed(folder, "a.test")

    def test_a_damaged_certificate_is_explained(self):
        path, _ = tls.self_signed(self.folder, "dailies.test", tls.QUANTUM, 40)
        self.assertEqual(tls.days_left(path), 39)
        path.write_text("nonsense")
        with self.assertRaisesRegex(Error, "quantum.crt is damaged"):
            tls.self_signed(self.folder, "dailies.test", tls.QUANTUM, 40)

    def test_older_versions_of_python_are_refused(self):
        with patch.object(tls, "available", return_value=False):
            with self.assertRaisesRegex(Error, "Python 3.15"):
                tls.server_context(self.folder, self.folder, "standard")
            with self.assertRaisesRegex(Error, "Python 3.15"):
                tls.probe("127.0.0.1", 1, "x")

    def test_the_context_asks_for_what_the_level_says(self):
        for level, groups in tls.GROUPS.items():
            with patch.object(tls, "available", return_value=True), patch("ssl.SSLContext") as made:
                context = tls.server_context(self.folder / "c", self.folder / "k", level)
            self.assertIs(context, made.return_value)
            self.assertEqual(context.minimum_version, ssl.TLSVersion.TLSv1_3)
            context.set_groups.assert_called_once_with(":".join(groups))
            context.set_ciphersuites.assert_called_once_with("TLS_AES_256_GCM_SHA384")
            context.load_cert_chain.assert_called_once()
        with patch.object(tls, "available", return_value=True), patch("ssl.SSLContext"):
            context = tls.server_context(Path("c"), Path("k"), "standard", (Path("c2"), Path("k2")))
        self.assertEqual(context.load_cert_chain.call_args.args, (Path("c2"), Path("k2")))
        self.assertEqual(tls.GROUPS["standard"][0], "X25519MLKEM768")
        self.assertTrue(all("MLKEM" in g for level in ("standard", "strict") for g in tls.GROUPS[level]))
        with patch.object(tls, "available", return_value=True), patch("ssl.SSLContext") as made:
            made.return_value.load_cert_chain.side_effect = ssl.SSLError("no")
            with self.assertRaisesRegex(Error, "belong together"):
                tls.server_context(self.folder / "c", self.folder / "k", "standard")

    def test_the_probe_reports_each_try(self):
        good = MagicMock()
        good.group.return_value, good.cipher.return_value = "X25519MLKEM768", ("TLS_AES_256_GCM_SHA384",)
        good.__enter__.return_value = good
        context = MagicMock()
        context.wrap_socket.side_effect = [
            good,
            good,
            ssl.SSLError("no"),
            ConnectionResetError(),
            ssl.SSLError(),
        ]
        with (
            patch.object(tls, "available", return_value=True),
            patch("ssl.create_default_context", return_value=context),
            patch("socket.create_connection"),
        ):
            rows = tls.probe("127.0.0.1", 1, "dailies.test")
            self.assertEqual([row["accepted"] for row in rows], [True, True, False, False, False])
            self.assertEqual(rows[-1]["version"], "TLS 1.2")
            context.wrap_socket.side_effect = ssl.SSLCertVerificationError("no")
            with self.assertRaisesRegex(Error, "not trusted"):
                tls.probe("127.0.0.1", 1, "dailies.test")

    def test_asking_for_the_page(self):
        secure = MagicMock()
        secure.recv.return_value = b"HTTP/1.1 200 OK"
        context = MagicMock()
        context.wrap_socket.return_value.__enter__.return_value = secure
        with patch("socket.create_connection") as made:
            self.assertTrue(tls.fetch("0.0.0.0", 1, "dailies.test", "https://dailies.test", context))
            self.assertEqual(made.call_args.args[0], ("127.0.0.1", 1))
            made.side_effect = OSError
            self.assertFalse(tls.fetch("127.0.0.1", 1, "dailies.test", "https://dailies.test", context))


@unittest.skipUnless(tls.available(), "needs Python 3.15 with OpenSSL 3.5")
class RealConnections(unittest.TestCase):
    """What is really negotiated, over a real socket on this computer."""

    @contextmanager
    def running(self, **changes: str):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        chosen = Server(self, address__port=str(port), **changes).settings
        server = uvicorn.Server(serve.configure(chosen))
        thread = threading.Thread(target=server.run)
        with patch.object(server, "install_signal_handlers", create=True):
            thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(0.02)
            yield chosen, port
        finally:
            server.should_exit = True
            thread.join()

    def accepted(self, level: str) -> set:
        with self.running(security__level=level) as (chosen, port):
            self.assertTrue(serve.healthy(chosen))
            rows = tls.probe("127.0.0.1", port, chosen.host, chosen.folder / "self-signed.crt")
        for row in rows:
            if row["accepted"]:
                self.assertEqual(
                    (row["negotiated"].lower(), row["cipher"]),
                    (row["offered"].lower(), "TLS_AES_256_GCM_SHA384"),
                )
        return {(row["version"], row["offered"]) for row in rows if row["accepted"]}

    def test_a_computer_can_trust_only_the_post_quantum_certificate(self):
        with self.running(security__quantum_certificate="true") as (chosen, port):
            self.assertTrue(serve.healthy(chosen))
            quantum, ours = chosen.quantum_certificate, chosen.folder / "self-signed.crt"
            for trusted, signatures, used in (
                (quantum, tls.QUANTUM_SIGNATURE, "mldsa65"),
                (ours, tls.SIGNATURES, "ecdsa_secp384r1_sha384"),
            ):
                rows = tls.probe("127.0.0.1", port, chosen.host, trusted, signatures)
                self.assertEqual({row["signature"] for row in rows if row["accepted"]}, {used})
            browser = tls.client_context(ours, *tls.GROUPS["standard"])
            ordinary = tls.client_context(quantum, *tls.GROUPS["standard"])
            for context, works in ((browser, True), (ordinary, False)):
                with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
                    if works:
                        with context.wrap_socket(raw, server_hostname=chosen.host) as secure:
                            self.assertEqual(secure.server_sigalg(), "ecdsa_secp384r1_sha384")
                    else:
                        with self.assertRaises(ssl.SSLCertVerificationError):
                            context.wrap_socket(raw, server_hostname=chosen.host)

    def test_slow_connections_cannot_hold_the_server(self):
        limits = dict(limits__connections="10", limits__connections_each="9", limits__request_seconds="5")
        request = b"POST /api/sign-in HTTP/1.1\r\nHost: dailies.test\r\n"
        ours = b"Origin: https://dailies.test\r\nX-Dailies: 1\r\nContent-Type: application/json\r\n"
        endings = (b"", b"X-More: ", ours + b"Content-Length: 50\r\n\r\nabc")
        with self.running(**limits) as (chosen, port):
            context = tls.client_context(chosen.folder / "self-signed.crt", *tls.GROUPS["standard"])
            held = []
            for number in range(12):
                raw = socket.create_connection(("127.0.0.1", port), timeout=10)
                self.addCleanup(raw.close)
                try:
                    held.append(context.wrap_socket(raw, server_hostname=chosen.host))
                    held[-1].sendall(request + endings[number % 3] if number % 4 else b"")
                    self.addCleanup(held[-1].close)
                except OSError:
                    continue
            began = time.monotonic()
            while not serve.healthy(chosen):
                self.assertLess(time.monotonic() - began, 9, "The slow connections still hold the server.")
                time.sleep(0.2)
            for each in held:
                with contextlib.suppress(OSError):
                    while each.recv(4096):
                        pass
            self.assertLess(time.monotonic() - began, 9)
            self.assertTrue(serve.healthy(chosen))

    def test_another_computer_connects_with_its_key(self):
        with self.running() as (chosen, port):
            with closing(SqliteStore(chosen.folder / "access.db")) as store:
                access = Access(store, via="test")
                olive = access.act_as(OWNER)
                access.add_project(olive, "Portal")
                _, secret = access.add_key(olive, "laptop", ["Portal"])
            trusted = str(chosen.folder / "self-signed.crt")

            def dial(address, *_, **__):
                return socket.create_connection(("127.0.0.1", port), 10)

            for certificate, answer in ((trusted, "Portal"), ("", "not trusted")):
                line = server_wire.Line(chosen.url, secret, certificate)
                self.addCleanup(line.close)
                line.http._create_connection = dial
                if certificate:
                    self.assertEqual(line.ask("GET")["projects"][0]["name"], answer)
                    self.assertEqual(line.http.sock.version(), "TLSv1.3")
                    self.assertIn(line.http.sock.group(), ("X25519MLKEM768",))
                else:
                    with self.assertRaisesRegex(server_wire.Unreachable, answer):
                        line.ask("GET")

    def test_a_connection_can_be_used_again(self):
        with self.running(limits__request_seconds="5") as (chosen, port):
            context = tls.client_context(chosen.folder / "self-signed.crt", *tls.GROUPS["standard"])
            address = http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=10)
            address.host = chosen.host
            address._create_connection = lambda *_: socket.create_connection(("127.0.0.1", port), 10)
            for _ in range(3):
                address.request("GET", "/api/sign-in", headers={"Host": "dailies.test"})
                reply = address.getresponse()
                self.assertEqual(
                    (reply.status, json.loads(reply.read())), (200, dict(providers=["github", "google"]))
                )
            address.close()

    def test_each_level(self):
        strong, stronger = ("TLS 1.3", "X25519MLKEM768"), ("TLS 1.3", "SecP384r1MLKEM1024")
        self.assertEqual(self.accepted("standard"), {strong, stronger})
        self.assertEqual(self.accepted("strict"), {stronger})
        self.assertEqual(
            self.accepted("compatible"), {strong, stronger, ("TLS 1.3", "X25519"), ("TLS 1.3", "secp384r1")}
        )


class Serving(unittest.TestCase):
    def setUp(self):
        self.server = Server(self)
        self.settings = self.server.settings

    def test_it_listens_only_here_until_somebody_chooses_otherwise(self):
        chosen = Server(self, address__listen="0.0.0.0").settings
        with patch.object(tls, "server_context"):
            self.assertEqual(serve.configure(self.settings).host, "127.0.0.1")
            self.assertEqual(serve.configure(chosen).host, "0.0.0.0")

    def test_the_first_start_makes_the_owner_and_a_link(self):
        (self.settings.folder / "access.db").unlink()
        link = serve.prepare(self.settings)
        self.assertTrue(link.startswith("https://dailies.test/invite#"))
        browser = self.server.browser()
        reply = browser.sign_in(OWNER, 7, invite=link.split("#")[1])
        self.assertEqual(reply.headers["location"], "/sign-in")
        self.assertIsNone(serve.prepare(self.settings), "no new link once the owner has signed in")

    def test_a_failed_first_start_leaves_nothing_behind(self):
        path = self.settings.folder / "access.db"
        path.unlink()
        with patch.object(Access, "start", side_effect=Error("no")), self.assertRaises(Error):
            serve.prepare(self.settings)
        self.assertFalse(path.exists())

    def test_the_owner_in_the_file_does_not_make_a_second_owner(self):
        self.assertIsNone(serve.prepare(Server(self, address__owner="other@example.com").settings))

    def test_running(self):
        with (
            patch("uvicorn.Server") as made,
            patch.object(tls, "available", return_value=True),
            patch.object(tls, "server_context") as context,
            patch.object(serve, "threading"),
            patch("os.umask"),
            redirect_stdout(StringIO()) as output,
        ):
            serve.run(self.settings)
            config = made.call_args.args[0]
            self.assertIs(config.ssl_context_factory(config, None), context.return_value)
            self.assertFalse(config.access_log or config.proxy_headers or config.server_header)
            self.assertIn("/invite#", output.getvalue())
            self.server.browser().sign_in(OWNER, 7, invite=output.getvalue().strip().split("#")[1])
            given = self.server.home / "own.pem"
            chosen = Server(self, address__certificate=str(given), address__private_key=str(given)).settings
            serve.configure(chosen)
            self.assertEqual(context.call_args.args, (given, given, "standard", None))
            both = dict(address__certificate=str(given), address__private_key=str(given))
            chosen = Server(self, **both, security__quantum_certificate="true").settings
            serve.configure(chosen)
            second = (chosen.folder / "quantum.crt", chosen.folder / "quantum.key")
            self.assertEqual(context.call_args.args, (given, given, "standard", second))
            self.assertEqual(chosen.quantum_certificate, second[0])
        with (
            redirect_stdout(StringIO()) as output,
            patch("uvicorn.Server"),
            patch.object(serve, "configure"),
        ):
            with (
                patch.object(serve, "threading"),
                patch("os.umask"),
                patch.object(tls, "available", return_value=True),
            ):
                serve.run(self.settings)
        self.assertNotIn("invite", output.getvalue())

    def test_both_certificates_must_work(self):
        chosen = Server(self, security__quantum_certificate="true").settings
        for ordinary, quantum in ((True, True), (False, True), (True, False)):
            works = {"self-signed.crt": ordinary, "quantum.crt": quantum}
            with (
                patch.object(tls, "client_context", side_effect=lambda path, *_, signatures: path.name),
                patch.object(tls, "fetch", side_effect=lambda *args, works=works: works[args[4]]),
            ):
                self.assertEqual(serve.healthy(chosen), ordinary and quantum)

    def test_what_is_said_at_the_start(self):
        chosen = Server(
            self, security__quantum_certificate="true", passkeys__post_quantum="require"
        ).settings
        with (
            patch("uvicorn.Server"),
            patch.object(tls, "available", return_value=True),
            patch.object(tls, "server_context"),
            patch.object(serve, "threading"),
            patch("os.umask"),
            redirect_stdout(StringIO()) as output,
        ):
            serve.run(chosen)
        self.assertIn("No owner has a post-quantum passkey", output.getvalue())
        self.assertIn("quantum.crt for 396 more days", output.getvalue())

    def test_old_data_is_dropped_while_running(self):
        stop = MagicMock()
        stop.wait.side_effect = [False, False, True]
        with (
            patch.object(Access, "tidy", side_effect=[None, StoreError("busy")]) as tidy,
            redirect_stdout(StringIO()) as output,
        ):
            serve.tidy_forever(self.settings, stop)
        self.assertEqual(tidy.call_count, 2)
        self.assertIn("StoreError", output.getvalue())


class Commands(unittest.TestCase):
    def setUp(self):
        self.server = Server(self)
        variables = {settings.FILE: str(self.server.home / "settings.toml"), "HOME": str(self.server.home)}
        self.enterContext(patch.dict(os.environ, variables))

    def run_command(self, *args: str) -> str:
        with redirect_stdout(StringIO()) as output:
            cli.main(list(args))
        return output.getvalue()

    def test_settings_commands(self):
        path = self.server.home / "new.toml"
        self.run_command("settings", "new", str(path))
        self.assertEqual((path.read_text(), stat.S_IMODE(path.stat().st_mode)), (settings.starter(), 0o600))
        with self.assertRaises(FileExistsError):
            self.run_command("settings", "new", str(path))
        self.assertIn("These settings are valid.", self.run_command("settings", "check"))
        listed = json.loads(self.run_command("settings", "list", "--json"))
        self.assertEqual({row["name"] for row in listed}, settings.BY_NAME.keys())
        with (
            patch.dict(os.environ, {settings.FILE: ""}),
            self.assertRaisesRegex(Error, "Name the settings file"),
        ):
            self.run_command("settings", "check")

    def test_people_commands_use_the_settings(self):
        link = json.loads(self.run_command("person", "invite", OWNER, "--json"))["link"]
        browser = self.server.browser()
        browser.sign_in(OWNER, 7, invite=link.split("#")[1])
        self.assertEqual(browser.get("/api/session").status_code, 200)
        self.assertIn("sign in again", self.run_command("person", "sign-out", OWNER))
        self.assertEqual(browser.get("/api/session").status_code, 401)
        with self.assertRaisesRegex(Error, "that you can sign out"):
            self.run_command("person", "sign-out", "nobody@example.com")

    def test_starting_and_checking(self):
        with patch.object(serve, "run") as run:
            self.run_command("serve")
        run.assert_called_once()
        with patch.object(tls, "available", return_value=True), self.assertRaisesRegex(Error, "Start the"):
            self.run_command("health")
        with patch.object(tls, "client_context"):
            with patch.object(tls, "fetch", return_value=True):
                self.assertIn("answers", self.run_command("health"))
            with (
                patch.object(tls, "fetch", return_value=False),
                self.assertRaisesRegex(Error, "not answer"),
            ):
                self.run_command("health")
        rows = [
            dict(offered="A", version="TLS 1.3", accepted=True, negotiated="A", cipher="C", signature="S"),
            dict(offered="B", version="TLS 1.3", accepted=False, negotiated=None, cipher=None),
        ]
        with patch.object(tls, "probe", return_value=rows):
            self.assertEqual(
                self.run_command("tls"),
                "TLS 1.3 A: accepted, A with C, signed with S\nTLS 1.3 B: refused\n",
            )
            self.run_command("tls", "--certificate", "x.pem")
        file = self.server.home / "settings.toml"
        file.write_text("security.quantum_certificate = true\n" + file.read_text())
        with patch.object(tls, "probe", side_effect=lambda *_: rows[:1]) as probe:
            self.assertEqual(self.run_command("tls").count("accepted"), 2)
        trusted = [(call.args[3].name, call.args[4:]) for call in probe.call_args_list]
        self.assertEqual(trusted, [("self-signed.crt", ()), ("quantum.crt", ("mldsa65",))])

    def test_missing_parts_are_explained(self):
        for name, error in (("uvicorn", Error), ("dailies.server.gone", ModuleNotFoundError)):
            missing = ModuleNotFoundError("no", name=name)
            with patch.object(serve, "run", side_effect=missing), self.assertRaises(error):
                self.run_command("serve")


class Upgrade(unittest.TestCase):
    def test_data_from_the_first_version_is_upgraded(self):
        from dailies.server import sqlite_store

        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "access.db"
        with patch.multiple(sqlite_store, STEPS=sqlite_store.STEPS[:1], SCHEMA_VERSION=1):
            with closing(SqliteStore(path, create=True)) as store:
                Access(store, via="test").start(OWNER, "Olive")
        with patch.multiple(sqlite_store, STEPS=(sqlite_store.STEPS[0], "nonsense;")):
            with contextlib.suppress(StoreError), closing(SqliteStore(path)):
                self.fail("a broken upgrade must not open")
        with closing(SqliteStore(path)) as store:
            self.assertEqual(store.person_by_email(OWNER).name, "Olive")
            self.assertEqual(store.passkeys("nobody"), [])


if __name__ == "__main__":
    unittest.main()
