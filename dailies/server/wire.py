"""Keep slow or greedy connections from using up the server.

Uvicorn waits for a request as long as the other side likes. Here every connection has a deadline
to send a whole request and to take its answer, and one address can hold only a share of them.
"""

import asyncio
import ipaddress

import h11
from uvicorn.protocols.http.h11_impl import H11Protocol

HANDSHAKE = 10  # Seconds to finish the TLS handshake.
ANSWER = 60  # Seconds to work out an answer and for the other side to take it.


def group(host: str) -> str:
    """Return who to count for an address. One home or phone can hold a whole IPv6 network."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "unknown"
    if address.version == 6 and not address.ipv4_mapped:
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


class Loop(asyncio.SelectorEventLoop):
    """Uvicorn offers no setting for the handshake, so set it where the server starts to listen."""

    async def create_server(self, *args, **options) -> asyncio.Server:
        if options.get("ssl"):
            options.setdefault("ssl_handshake_timeout", HANDSHAKE)
        return await super().create_server(*args, **options)


class Guarded(H11Protocol):
    request_seconds = 15
    most_each = 100
    timer: asyncio.TimerHandle | None = None
    answering: object = None
    holder = ""

    def _within(self, seconds: float | None) -> None:
        if self.timer:
            self.timer.cancel()
        self.timer = self.loop.call_later(seconds, self._give_up) if seconds else None

    def _give_up(self) -> None:
        # The other side has had its time, so do not wait for it to take a goodbye either.
        self.transport.abort()

    def connection_made(self, transport) -> None:
        super().connection_made(transport)
        self.holder = group(self.client[0] if self.client else "")
        if sum(getattr(each, "holder", "") == self.holder for each in self.connections) > self.most_each:
            transport.abort()
            return
        self._within(self.request_seconds)

    def data_received(self, data: bytes) -> None:
        waiting = self.conn.their_state is h11.IDLE and not self.conn.trailing_data[0]
        if self.timer is None or (waiting and self.answering is None):
            # Count from the first byte, because browsers open connections before they need them.
            self._within(self.request_seconds)
        super().data_received(data)

    def handle_events(self) -> None:
        """Give each request its own deadlines. One that was sent early starts here, without new data."""
        super().handle_events()
        if self.transport.is_closing():
            self._closing()
        elif self.cycle and not self.cycle.response_complete:
            if self.conn.their_state not in (h11.DONE, h11.MUST_CLOSE):
                if self.timer is None:
                    self._within(self.request_seconds)
            elif self.answering is not self.cycle:
                # Set this once, so that sending a byte now and then does not buy more time.
                self.answering = self.cycle
                self._within(ANSWER)

    def on_response_complete(self) -> None:
        self._within(None)
        super().on_response_complete()
        if self.transport.is_closing():
            self._closing()

    def timeout_keep_alive_handler(self) -> None:
        super().timeout_keep_alive_handler()
        self._closing()

    def _closing(self) -> None:
        """Do not wait forever for the other side to take the rest before the connection closes."""
        if self.timer is None:
            self._within(ANSWER)

    def connection_lost(self, exc: Exception | None) -> None:
        self._within(None)
        super().connection_lost(exc)


def protocol(request_seconds: int, most_each: int) -> type[Guarded]:
    return type("Guarded", (Guarded,), dict(request_seconds=request_seconds, most_each=most_each))
