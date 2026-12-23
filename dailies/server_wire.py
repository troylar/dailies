"""Talk to a shared server with a key, over TLS 1.3 with a post-quantum key exchange."""

import http.client
import json
import os
import ssl
import stat
from pathlib import Path
from urllib.parse import urlsplit

from . import vault
from .outbox import Connection
from .tracker import Error, require

SERVICE = "org.dailies.server.v1"
GROUPS = "X25519MLKEM768:SecP384r1MLKEM1024"
MOST = 16 * 1024 * 1024
KEYRING = (
    "Install the key store support with pip install 'dailies-tracker[connect]', or name a private file"
    " with --key-file."
)


class Unreachable(Error):
    """No answer that settles anything. Keep the change and try later."""

    broken = False  # The server failed on this request itself, so trying forever may never help.


class BadKey(Error):
    """The key does not work. Keep the change until there is a new key."""


class Declined(Error):
    """The server read the request and refused it."""

    access = False  # The key may not do this, or no longer may.


def checked_url(value: str) -> str:
    parts = urlsplit(value.strip().rstrip("/"))
    try:
        port = parts.port
    except ValueError:
        port = -1
    plain = f"https://{parts.hostname or ''}" + (f":{port}" if port else "")
    require(
        parts.scheme == "https" and parts.hostname and plain == value.strip().rstrip("/").lower(),
        "Use the server's address, such as https://dailies.example.com.",
    )
    return plain


def context(certificate: str = "") -> ssl.SSLContext:
    require(
        ssl.OPENSSL_VERSION_INFO >= (3, 5),
        f"Connecting needs Python with OpenSSL 3.5 or later. This one has {ssl.OPENSSL_VERSION}.",
    )
    try:
        chosen = ssl.create_default_context(cafile=certificate or None)
    except OSError as exc:
        raise Error(f"Cannot read the certificate at {certificate}.") from exc
    chosen.minimum_version = ssl.TLSVersion.TLSv1_3
    # Python 3.15 can insist on a post-quantum exchange from this side too. Earlier versions offer it
    # first, and the server insists on it.
    if hasattr(chosen, "set_groups"):
        chosen.set_groups(GROUPS)
    return chosen


# Keys


def account(url: str, uid: str) -> str:
    return f"{url}#{uid}"


def key_store():
    try:
        return vault.backend()
    except (ImportError, KeyError) as exc:
        raise Error(KEYRING) from exc


def save_key(url: str, uid: str, secret: str) -> None:
    key_store().set_password(SERVICE, account(url, uid), secret)


def forget_key(url: str, uid: str) -> None:
    store = key_store()
    if store.get_password(SERVICE, account(url, uid)):
        store.delete_password(SERVICE, account(url, uid))


def read_key_file(name: str) -> str:
    path = Path(name).expanduser()
    try:
        with path.open("rb") as file:
            state = os.fstat(file.fileno())
            private = os.name == "nt" or not stat.S_IMODE(state.st_mode) & 0o077
            require(private, f"Others can read {path}. Run chmod 600 on it.")
            return file.read(1024).decode("ascii").strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise Error(f"Cannot read the key in {path}.") from exc


def key(row: Connection) -> str:
    if row.key_file:
        secret = read_key_file(row.key_file)
    else:
        store = key_store()
        try:
            secret = store.get_password(SERVICE, account(row.url, row.uid))
        except Exception as exc:  # Each system's key store has its own errors.
            raise BadKey("This computer's key store is locked or unavailable.") from exc
    if not secret:
        raise BadKey(f"There is no key for {row.project} on this computer. Connect again.")
    return secret


class Line:
    """One connection to a server. It never follows a redirect, so a key goes nowhere else."""

    def __init__(self, url: str, secret: str, certificate: str = "", timeout: int = 5):
        parts = urlsplit(url)
        # A line break in a header could smuggle in a second request.
        require(secret.isascii() and secret.isprintable() and " " not in secret, "This key is not valid.")
        self.secret = secret
        self.http = http.client.HTTPSConnection(
            parts.hostname or "", parts.port or 443, timeout=timeout, context=context(certificate)
        )

    def close(self) -> None:
        self.http.close()

    def _exchange(self, method: str, body: bytes | None) -> tuple[int, bytes]:
        headers = {"Authorization": "Bearer " + self.secret, "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            self.http.request(method, "/api/assistant", body, headers)
            reply = self.http.getresponse()
            return reply.status, reply.read(MOST + 1)
        except ssl.SSLCertVerificationError as exc:
            self.close()
            raise Unreachable("The server's certificate is not trusted. Nothing was sent.") from exc
        except (OSError, http.client.HTTPException) as exc:
            self.close()
            raise Unreachable("The server cannot be reached.") from exc

    def ask(self, method: str, body: dict | None = None) -> dict:
        status, raw = self._exchange(method, None if body is None else json.dumps(body).encode())
        try:
            answer = json.loads(raw) if len(raw) <= MOST else None
        except (ValueError, RecursionError):
            answer = None
        if not isinstance(answer, dict):
            raise Unreachable("Something else answered at the server's address.")
        if status == 200:
            return answer
        # The text comes from the server. Show it on one line, whatever it holds.
        said = "".join(c if c.isprintable() else " " for c in str(answer.get("error", status)))[:500]
        if status == 401:
            raise BadKey(said)
        if status in (400, 403):
            declined = Declined(said)
            declined.access = status == 403
            raise declined
        error = Unreachable(said)
        error.broken = status == 500
        raise error


def open_line(row: Connection) -> Line:
    return Line(row.url, key(row), row.certificate, row.timeout)
