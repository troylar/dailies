"""Start the web server: check the settings, prepare the data and answer over TLS."""

import multiprocessing
import os
import ssl
import threading
import time
from collections.abc import Callable
from contextlib import closing

import uvicorn

from ..tracker import require
from . import backups, sqlite_chain, sqlite_projects, sqlite_upgrades, tls, wire
from .access import Access, Caller
from .passkeys import post_quantum
from .settings import Settings
from .sign_in import SignIn
from .sqlite_store import SqliteStore
from .web import Site, invite_link

DATA_FILE = "access.db"
TIDY = 6 * 3600
SILENT_LOOK = 60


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


def close_runs_forever(settings: Settings, stop: threading.Event) -> None:
    """Record runs that never reported back."""
    while not stop.wait(SILENT_LOOK):
        sqlite_projects.close_silent(settings.folder)


def backups_apart(settings: Settings, stop: threading.Event, context=None) -> None:
    """Keep a process that makes backups. Checking and packing a large history there holds nobody up."""
    context = context or multiprocessing.get_context("spawn")
    done = context.Event()
    while True:
        child = context.Process(target=backups.make_apart, args=(settings, done), daemon=True)
        child.start()
        while child.is_alive():
            if stop.wait(1):
                done.set()
                child.join(10)  # One that is still working is ended with the server.
                return
        if stop.wait(SILENT_LOOK):
            return


def configure(settings: Settings, clock: Callable[[], float] = time.time) -> uvicorn.Config:
    certificate, private_key = settings.certificate, settings.private_key
    if certificate is None or private_key is None:
        certificate, private_key = tls.self_signed(settings.folder, settings.host)
    second = None
    if settings["security.quantum_certificate"]:
        days = settings["security.quantum_certificate_days"]
        second = tls.self_signed(settings.folder, settings.host, tls.QUANTUM, days)
    context = tls.server_context(certificate, private_key, settings["security.level"], second)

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


def insist(settings: Settings) -> None:
    """Sign out owners who have an ordinary passkey, because it may have confirmed an open session."""
    with closing(SqliteStore(settings.folder / DATA_FILE)) as store:
        with store.transaction():
            owners = {owner.id: store.passkeys(owner.id) for owner in store.owners()}
            for owner, keys in owners.items():
                if not all(map(post_quantum, keys)):
                    store.drop_sessions(owner)
    if not any(post_quantum(key) for keys in owners.values() for key in keys):
        print(
            'No owner has a post-quantum passkey yet. With passkeys.post_quantum = "require", an owner needs '
            'a device that can make one. Use "prefer" if you have none.',
            flush=True,
        )


def notice(settings: Settings) -> None:
    """Say when connected computers will need a new certificate file."""
    if path := settings.quantum_certificate:
        print(
            f"Connected computers can trust {path} for {tls.days_left(path)} more days. "
            "After that, restart and copy the new file to them.",
            flush=True,
        )


def run(settings: Settings) -> None:
    os.umask(0o077)
    require(tls.available(), "The server needs Python 3.15 or later with OpenSSL 3.5 or later.")
    sqlite_upgrades.upgrade(settings.folder)  # Before anything else is changed.
    link = prepare(settings)
    sqlite_chain.seal_all(settings.folder)
    config = configure(settings)
    if settings["passkeys.post_quantum"] == "require":
        insist(settings)
    notice(settings)
    if settings["backups.to"]:
        backups.Backups(settings)  # Stop now if the key or a needed part is missing.
    print(f"Dailies is at {settings.url}", flush=True)
    if link:
        print(f"Open this link once to sign in as {settings.owner}:\n{link}", flush=True)
    stop = threading.Event()
    threading.Thread(target=tidy_forever, args=(settings, stop), daemon=True).start()
    threading.Thread(target=close_runs_forever, args=(settings, stop), daemon=True).start()
    if settings["backups.to"]:
        threading.Thread(target=backups_apart, args=(settings, stop), daemon=True).start()
    try:
        uvicorn.Server(config).run()
    finally:
        stop.set()


def healthy(settings: Settings) -> bool:
    """Ask the running server for its sign-in page, over a real connection with each of its certificates."""
    checks = [(settings.certificate or settings.folder / "self-signed.crt", tls.SIGNATURES)]
    if settings.quantum_certificate:
        checks.append((settings.quantum_certificate, tls.QUANTUM_SIGNATURE))
    listen, port = settings["address.listen"], settings["address.port"]
    contexts = [
        tls.client_context(trusted, *tls.GROUPS["compatible"], signatures=signatures)
        for trusted, signatures in checks
    ]
    return all(tls.fetch(listen, port, settings.host, settings.url, context) for context in contexts)
