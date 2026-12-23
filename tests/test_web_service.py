"""A background service belongs to one local workspace and never signals arbitrary processes."""

import errno
import io
import json
import os
import socket
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from dailies import cli, team_crypto, web
from dailies import web_service as service
from dailies.tracker import Error


class Background(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.home / "work.db"
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), DAILIES_DB=str(self.path)))

    def call(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["web", *args, "--json"]), 0)
            return json.loads(out.getvalue())

    def test_loopback_bind_is_offline(self):
        with (
            patch.object(socket, "getfqdn", side_effect=AssertionError),
            web.server(self.path, 0, False) as server,
        ):
            self.assertEqual(server.server_name, "127.0.0.1")
            self.assertEqual(server.server_port, server.socket.getsockname()[1])

    def test_lifecycle(self):
        with self.assertRaises(Error):
            self.call()
        self.assertEqual(self.call("status"), dict(running=False))
        self.addCleanup(self.call, "stop")
        state = self.call("start")
        self.assertFalse(state["edit"])
        self.assertTrue(state["url"].endswith("/now"))
        self.assertEqual(self.call("start"), state)
        self.assertEqual(self.call("status"), state)
        with self.assertRaisesRegex(Error, "already running"):
            self.call("start", "--edit")
        with patch.object(service.webbrowser, "open") as launch, redirect_stdout(io.StringIO()):
            cli.main(["web", "start"])
            launch.assert_called_once_with(state["url"])
        client = HTTPConnection("127.0.0.1", state["port"], timeout=5)
        client.request("GET", "/")
        response = client.getresponse()
        self.assertEqual(response.status, 200)
        response.read()
        client.close()
        with patch.dict(os.environ, DAILIES_DB=str(self.home / "other.db")):
            try:
                other = self.call("start", "--edit", "--team-folder", str(self.home))
                self.assertTrue(other["edit"])
                self.assertTrue(other["url"].endswith("#view=team"))
                self.assertNotEqual(other["port"], state["port"])
            finally:
                self.call("stop")
        self.assertEqual(self.call("status"), state)
        self.assertFalse(self.call("stop")["running"])
        self.assertFalse(self.call("stop")["running"])
        self.assertTrue(self.call("start", "--demo")["demo"])

    def test_reopen_same_team_folder_from_another_path(self):
        team = self.home / "team"
        team.mkdir()
        alias = self.home / "alias"
        alias.symlink_to(team, target_is_directory=True)
        other = self.home / "different"
        other.mkdir()
        self.addCleanup(self.call, "stop")
        initial = self.call("start", "--team-folder", str(team))
        self.assertTrue(initial["team"])
        self.assertNotIn("folder", initial)
        self.assertEqual(self.call("start", "--team-folder", str(alias)), initial)
        with self.assertRaisesRegex(Error, "already running"):
            self.call("start", "--team-folder", str(other))
        self.assertEqual(self.call("status"), initial)
        marker = service.private_root(self.path) / "running.json"
        legacy = json.loads(marker.read_text())
        self.assertNotIn(str(team), marker.read_text())
        del legacy["folder"]
        marker.write_text(json.dumps(legacy))
        self.assertEqual(self.call("status"), initial)
        with self.assertRaisesRegex(Error, "already running"):
            self.call("start", "--team-folder", str(team))

    def test_team_trust_is_part_of_background_server_identity(self):
        incoming = self.home / "team"
        incoming.mkdir()
        trusted = self.home / "trust.yaml"
        trusted.write_text("version: 1\nexchange: pilot\npublishers: {}\n")
        self.addCleanup(self.call, "stop")
        with self.assertRaisesRegex(Error, "with --team-folder"):
            self.call("start", "--team-trust", str(trusted))
        params = ("--team-folder", str(incoming))
        self.call("start", *params)
        with self.assertRaisesRegex(Error, "already running"):
            self.call("start", *params, "--team-trust", str(trusted))
        self.call("stop")
        signed = self.call("start", *params, "--team-trust", str(trusted))
        self.assertEqual(self.call("start", *params, "--team-trust", str(trusted)), signed)
        with self.assertRaisesRegex(Error, "already running"):
            self.call("start", *params)
        self.assertNotIn(str(trusted), (service.private_root(self.path) / "running.json").read_text())
        recipient = self.home / "recipient.key"
        team_crypto.keygen(recipient)
        signed_opts = (*params, "--team-trust", str(trusted))
        encrypted_opts = (*signed_opts, "--recipient-key", str(recipient))
        with self.assertRaisesRegex(Error, "already running"):
            self.call("start", *encrypted_opts)
        self.call("stop")
        encrypted = self.call("start", *encrypted_opts)
        self.assertEqual(self.call("start", *encrypted_opts), encrypted)
        with self.assertRaisesRegex(Error, "already running"):
            self.call("start", *signed_opts)

    def test_invalid_readiness(self):
        with (
            patch.object(service.socket.socket, "recv", return_value=b""),
            self.assertRaisesRegex(Error, "did not start"),
        ):
            self.call("start")

    def test_busy_port_and_stale_state(self):
        root = service.private_root(self.path)
        marker = root / "running.json"
        marker.write_text("stale")
        with web.server(self.path, 0, False) as foreground:
            with self.assertRaisesRegex(Error, "already in use"):
                self.call("start", "--port", str(foreground.server_port))
            # The refused worker reports the busy port just before it exits. Until then, stop would act on it.
            deadline = time.monotonic() + 10
            while service.running(root) and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertFalse(service.running(root))
            self.assertFalse(self.call("stop")["running"])
            self.assertTrue(foreground.socket.fileno() >= 0)
        with patch.object(service, "running", return_value=True):
            with self.assertRaisesRegex(Error, "Invalid dashboard"):
                self.call("status")
            with (
                patch.object(service.time, "monotonic", side_effect=[0, 12]),
                self.assertRaisesRegex(Error, "pending"),
            ):
                self.call("stop")
        root.chmod(0o755)
        with self.assertRaisesRegex(Error, "private"):
            self.call("status")

    def test_redirected_state_stays_untouched(self):
        other = self.home / "elsewhere"
        other.mkdir()
        (self.home / ".local").symlink_to(other, target_is_directory=True)
        with self.assertRaisesRegex(Error, "private"):
            self.call("start")
        self.assertEqual(list(other.iterdir()), [])

    def test_worker_does_not_report_unrelated_errors_as_port_conflicts(self):
        root = service.private_root(self.path)
        sender, receiver = socket.socketpair()
        with (
            sender,
            receiver,
            patch.object(web, "serve", side_effect=PermissionError(errno.EACCES, "Denied")),
        ):
            sender.sendall(json.dumps([str(self.path), {}]).encode() + b"\n")
            with self.assertRaises(PermissionError):
                service.worker(root, receiver)
            self.assertEqual(sender.recv(2), b"")

    def test_launch_handshake(self):
        root = service.private_root(self.path)
        opts = dict(demo=False, edit=False, no_open=True, port=0, team_folder=None)
        for ack in (b"", b"1"):
            parent, child = socket.socketpair()
            marker = root / "running.json"
            marker.touch()
            with (
                ThreadPoolExecutor(1) as pool,
                parent,
                child,
                patch.object(
                    web.ThreadingHTTPServer, "handle_request", side_effect=marker.unlink
                ) as request,
            ):
                parent.settimeout(5)
                future = pool.submit(service.worker, root, child)
                parent.sendall(json.dumps([str(self.path), opts]).encode() + b"\n")
                self.assertEqual(len(parent.recv(2)), 2)
                parent.sendall(ack)
                parent.close()
                future.result(5)
                self.assertEqual(request.call_count, int(bool(ack)))
