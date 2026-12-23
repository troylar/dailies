"""Start the web server: check the settings, prepare the data and answer over TLS."""

import os
import ssl
import threading
import time
from collections.abc import Callable
from contextlib import closing

import uvicorn

from ..tracker import require
from . import backups, tls, wire
from .access import Access, Caller
from .settings import Settings
from .sign_in import SignIn
from .sqlite_store import SqliteStore
from .web import Site, invite_link

DATA_FILE = "access.db"
TIDY = 6 * 3600


def prepare(settings: Settings) -> str | None:
    """Create the data on the first start. Return a sign-in link while the owner has no account linked."""
    path = settings.folder / DATA_FILE
    settings.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    creating = not path.exists()
    with closing(SqliteStore(path, create=creating)) as store:
        access = Access(store, via="server", rules=settings.rules)
        if creating:
            try:
                access.start(settings.owner, "")
            except BaseException:
                path.unlink()
                raise
        access.tidy()
        person = store.person_by_email(settings.owner)
        if person is None or not person.owner or store.linked(person.id):
            return None
        code = SignIn(access, settings.lengths).invite(Caller(person.id), settings.owner)
    return invite_link(settings, code)


def tidy_forever(settings: Settings, stop: threading.Event) -> None:
    """Drop what has expired a few times a day."""
    while not stop.wait(TIDY):
        try:
            with closing(SqliteStore(settings.folder / DATA_FILE)) as store:
                Access(store, via="server", rules=settings.rules).tidy()
        except Exception as error:
            print(f"dailies-server: could not drop old data ({type(error).__name__}).", flush=True)


def configure(settings: Settings, clock: Callable[[], float] = time.time) -> uvicorn.Config:
    certificate, private_key = settings.certificate, settings.private_key
    if certificate is None or private_key is None:
        certificate, private_key = tls.self_signed(settings.folder, settings.host)
    context = tls.server_context(certificate, private_key, settings["security.level"])

    def ready(config: uvicorn.Config, default: Callable[[], ssl.SSLContext]) -> ssl.SSLContext:
        return context

    return uvicorn.Config(
        Site(settings, clock=clock),
        host=settings["address.listen"],
        port=settings["address.port"],
        ssl_context_factory=ready,
        http=wire.protocol(settings["limits.request_seconds"], settings["limits.connections_each"]),
        loop="dailies.server.wire:Loop",
        ws="none",
        lifespan="off",
        interface="asgi3",
        access_log=False,  # Addresses can hold project names and one-time codes.
        log_level="warning",
        server_header=False,
        proxy_headers=False,  # Otherwise anyone could claim another address.
        limit_concurrency=settings["limits.connections"],
        h11_max_incomplete_event_size=16 * 1024,
        timeout_keep_alive=10,
        timeout_graceful_shutdown=10,
    )


def run(settings: Settings) -> None:
    os.umask(0o077)
    require(tls.available(), "The server needs Python 3.15 or later with OpenSSL 3.5 or later.")
    link = prepare(settings)
    config = configure(settings)
    if settings["backups.to"]:
        backups.Backups(settings)  # Stop now if the key or a needed part is missing.
    print(f"Dailies is at {settings.url}", flush=True)
    if link:
        print(f"Open this link once to sign in as {settings.owner}:\n{link}", flush=True)
    stop = threading.Event()
    threading.Thread(target=tidy_forever, args=(settings, stop), daemon=True).start()
    if settings["backups.to"]:
        threading.Thread(target=backups.make_forever, args=(settings, stop), daemon=True).start()
    try:
        uvicorn.Server(config).run()
    finally:
        stop.set()


def healthy(settings: Settings) -> bool:
    """Ask the running server for its sign-in page, over a real connection."""
    trusted = settings.certificate or settings.folder / "self-signed.crt"
    context = tls.client_context(trusted, *tls.GROUPS["compatible"])
    return tls.fetch(
        settings["address.listen"], settings["address.port"], settings.host, settings.url, context
    )
