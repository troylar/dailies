"""Deadlines and shares for connections, over plain sockets on this computer. TLS has its own tests."""

import asyncio
import contextlib
import socket
import threading
import time
import unittest
from unittest.mock import AsyncMock, patch

try:
    import uvicorn

    from dailies.server import wire
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

GET = b"GET / HTTP/1.1\r\nHost: a\r\n\r\n"
READ = b"POST /read HTTP/1.1\r\nHost: a\r\nContent-Length: 99\r\n\r\n"


async def app(scope, receive, send):
    if scope["path"] == "/stuck":
        await asyncio.sleep(30)
    if scope["path"] == "/read":
        while (await receive()).get("more_body"):
            pass
    if scope["path"] == "/large":
        await send({"type": "http.response.start", "status": 200, "headers": []})
        for _ in range(64):
            await send({"type": "http.response.body", "body": bytes(1 << 18), "more_body": True})
        return await send({"type": "http.response.body", "body": b""})
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-length", b"2")]})
    await send({"type": "http.response.body", "body": b"ok"})


class Connections(unittest.TestCase):
    def setUp(self):
        config = uvicorn.Config(
            app,
            port=0,
            http=wire.protocol(1, 3),
            loop="dailies.server.wire:Loop",
            lifespan="off",
            log_level="critical",
            timeout_graceful_shutdown=1,
        )
        self.server = uvicorn.Server(config)
        thread = threading.Thread(target=self.server.run)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(setattr, self.server, "should_exit", True)
        while not self.server.started:
            time.sleep(0.01)
        self.port = self.server.servers[0].sockets[0].getsockname()[1]

    def open(self, data: bytes = b"") -> socket.socket:
        made = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.addCleanup(made.close)
        made.sendall(data)
        return made

    @staticmethod
    def answer(made: socket.socket) -> bytes:
        found = b""
        while not found.endswith(b"ok"):
            found += made.recv(4096)
        return found

    @staticmethod
    def rest(made: socket.socket) -> bytes:
        found = b""
        with contextlib.suppress(ConnectionError):
            while part := made.recv(4096):
                found += part
        return found

    def test_an_unfinished_request_is_cut_off(self):
        began = time.monotonic()
        waiting = [self.open(data) for data in (b"", GET[:-2])]
        self.assertEqual([self.rest(each) for each in waiting], [b"", b""])
        self.assertLess(time.monotonic() - began, 5)

    def test_time_counts_from_the_first_byte(self):
        made = self.open()
        time.sleep(0.7)
        made.sendall(GET[:-2])
        time.sleep(0.6)
        made.sendall(GET[-2:])
        self.answer(made)
        slow = self.open(GET[:-2] + b"X-A: ")
        for _ in range(4):
            time.sleep(0.3)
            with contextlib.suppress(ConnectionError):
                slow.sendall(b"a")
        self.assertEqual(self.rest(slow), b"")

    def test_a_later_request_on_the_same_connection_has_a_deadline_too(self):
        made = self.open(GET)
        self.assertIn(b"200 OK", self.answer(made))
        made.sendall(GET)
        self.assertIn(b"200 OK", self.answer(made))
        made.sendall(GET[:-2])
        self.assertEqual(self.rest(made), b"")

    def test_an_answer_that_takes_too_long_is_cut_off(self):
        with patch.object(wire, "ANSWER", 0.2):
            self.assertEqual(self.rest(self.open(GET.replace(b"/ ", b"/stuck "))), b"")

    def left(self, seconds: float) -> int:
        """Return how many connections the server still holds after waiting up to these seconds."""
        until = time.monotonic() + seconds
        while self.server.server_state.connections and time.monotonic() < until:
            time.sleep(0.05)
        return len(self.server.server_state.connections)

    def test_requests_sent_early_have_a_deadline_too(self):
        large = GET.replace(b"/ ", b"/large ")
        for name, sent in (
            ("never reads", GET + large * 5),
            ("sends a byte now and then", large),
            ("sends a body byte now and then", READ + b"x"),
            (
                "stops within the next request",
                GET + b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: 9\r\n\r\nx",
            ),
            (
                "stops while the app reads",
                GET + READ + b"x",
            ),
            ("closes after one answer", GET.replace(b"\r\n\r\n", b"\r\nConnection: close\r\n\r\n")),
            ("sends nonsense at once", b"nonsense\r\n\r\n"),
            ("sends nonsense next", GET + b"nonsense\r\n\r\n"),
            ("sends nonsense", large + b"nonsense\r\n\r\n"),
            ("asks to close", large.replace(b"\r\n\r\n", b"\r\nConnection: close\r\n\r\n")),
        ):
            with self.subTest(name), patch.object(wire, "ANSWER", 1):
                made = self.open(sent)
                if "byte" in name:
                    for _ in range(4):
                        time.sleep(0.3)
                        with contextlib.suppress(ConnectionError):
                            made.sendall(b"G")
                time.sleep(0.1)
                self.assertEqual(self.left(8), 0)

    def test_an_idle_connection_that_takes_nothing_is_closed(self):
        made = self.open(GET)
        self.answer(made)
        (held,) = self.server.server_state.connections
        with patch.object(wire, "ANSWER", 0.2), patch.object(held.transport, "close"):
            held.loop.call_soon_threadsafe(held.timeout_keep_alive_handler)
            self.assertEqual(self.left(2), 0)

    def test_one_address_holds_only_its_share(self):
        held = [self.open(GET) for _ in range(3)]
        for each in held:
            self.assertIn(b"200 OK", self.answer(each))
        self.assertEqual(self.rest(self.open()), b"")

    def test_the_handshake_has_a_deadline(self):
        loop = wire.Loop()
        self.addCleanup(loop.close)
        with patch.object(asyncio.SelectorEventLoop, "create_server", new=AsyncMock()) as made:
            loop.run_until_complete(loop.create_server(ssl=object()))
            loop.run_until_complete(loop.create_server())
        given = [call.kwargs.get("ssl_handshake_timeout") for call in made.call_args_list]
        self.assertEqual(given, [wire.HANDSHAKE, None])


if __name__ == "__main__":
    unittest.main()
