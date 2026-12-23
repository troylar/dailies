"""A software passkey, fake providers and a browser for the server's tests. Nothing here uses a network."""

import asyncio
import base64
import hashlib
import json
import os
import tempfile
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import cbor2
import httpx2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, mldsa
from joserfc import jwt
from joserfc.jwk import RSAKey

from dailies.server import settings
from dailies.server.access import Access
from dailies.server.sign_in import SignIn
from dailies.server.sqlite_store import SqliteStore
from dailies.server.web import Site

URL = "https://dailies.test"
OWNER = "olive@example.com"


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class Authenticator:
    """Answers passkey prompts the way a phone or security key does."""

    def __init__(self, url: str = URL, *, verified: bool = True, quantum: bool = False):
        self.url, self.host, self.verified = url, url.removeprefix("https://"), verified
        self.quantum = quantum
        self.key = (
            mldsa.MLDSA65PrivateKey.generate() if quantum else ec.generate_private_key(ec.SECP256R1())
        )
        self.id, self.count = os.urandom(32), 0

    def _data(self, made: bool) -> bytes:
        self.count += 1
        flags = 0x01 | (0x04 if self.verified else 0) | (0x40 if made else 0)
        return hashlib.sha256(self.host.encode()).digest() + bytes([flags]) + self.count.to_bytes(4, "big")

    def _client(self, kind: str, challenge: str) -> bytes:
        return json.dumps(dict(type=kind, challenge=challenge, origin=self.url, crossOrigin=False)).encode()

    def _answer(self, response: dict) -> dict:
        return dict(id=b64(self.id), rawId=b64(self.id), type="public-key", response=response)

    def create(self, options: dict) -> dict:
        if self.quantum:
            public = {1: 7, 3: -49, -1: self.key.public_key().public_bytes_raw()}
        else:
            point = self.key.public_key().public_numbers()
            public = {1: 2, 3: -7, -1: 1, -2: point.x.to_bytes(32, "big"), -3: point.y.to_bytes(32, "big")}
        data = (
            self._data(True) + bytes(16) + len(self.id).to_bytes(2, "big") + self.id + cbor2.dumps(public)
        )
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data})
        client = self._client("webauthn.create", options["challenge"])
        return self._answer(dict(clientDataJSON=b64(client), attestationObject=b64(attestation)))

    def get(self, options: dict) -> dict:
        data, client = self._data(False), self._client("webauthn.get", options["challenge"])
        how = () if self.quantum else (ec.ECDSA(hashes.SHA256()),)
        signature = self.key.sign(data + hashlib.sha256(client).digest(), *how)
        return self._answer(
            dict(clientDataJSON=b64(client), authenticatorData=b64(data), signature=b64(signature))
        )


class FakeProviders:
    """Stands in for Google and GitHub, and remembers what it was sent."""

    def __init__(self, clock):
        self.clock, self.key = (
            clock,
            RSAKey.generate_key(2048, {"kid": "one", "use": "sig", "alg": "RS256"}),
        )
        self.account = dict(id=7, emails=[(OWNER, True)])
        self.claims: dict = {}
        self.nonce, self.sent, self.fail = "", [], False
        self.transport = httpx2.MockTransport(self.answer)

    def answer(self, request: httpx2.Request) -> httpx2.Response:
        self.sent.append(request)
        path = f"{request.url.host}{request.url.path}"
        if self.fail:
            return httpx2.Response(500, text="secret-code")
        if path == "oauth2.googleapis.com/token":
            email, verified = self.account["emails"][0]
            claims = dict(
                iss="https://accounts.google.com",
                aud="google-id",
                sub=str(self.account["id"]),
                exp=int(self.clock()) + 600,
                iat=int(self.clock()),
                nonce=self.nonce,
                email=email,
                email_verified=verified,
            )
            token = jwt.encode({"alg": "RS256", "kid": "one"}, claims | self.claims, self.key)
            return httpx2.Response(200, json=dict(access_token="a", token_type="Bearer", id_token=token))
        return httpx2.Response(
            200,
            json={
                "www.googleapis.com/oauth2/v3/certs": {"keys": [self.key.as_dict(private=False)]},
                "github.com/login/oauth/access_token": dict(access_token="a", token_type="bearer"),
                "api.github.com/user": dict(id=self.account["id"], login="anyone"),
                "api.github.com/user/emails": [
                    dict(email=email, verified=verified) for email, verified in self.account["emails"]
                ],
            }[path],
        )


class Server:
    """A whole server in a temporary folder, with a clock that tests can move."""

    def __init__(self, test, **changes: str):
        self.home = Path(test.enterContext(tempfile.TemporaryDirectory()))
        self.time = float(int(time.time()))
        (self.home / "secrets").mkdir()
        for name in ("google", "github"):
            (self.home / "secrets" / name).write_text(f"{name}-secret\n")
            (self.home / "secrets" / name).chmod(0o600)
        (self.home / "settings.toml").write_text(
            f'[address]\nowner = "{OWNER}"\nurl = "{URL}"\n'
            + "".join(
                f'[sign_in.{n}]\nenabled = true\nclient_id = "{n}-id"\nclient_secret_file = "secrets/{n}"\n'
                for n in ("google", "github")
            )
        )
        names = {name.replace("__", "."): value for name, value in changes.items()}
        self.settings = settings.load(
            self.home / "settings.toml",
            {settings.BY_NAME[name].variable: value for name, value in names.items()},
        )
        self.settings.folder.mkdir(mode=0o700)
        with closing(SqliteStore(self.settings.folder / "access.db", create=True)) as store:
            Access(store, via="test", clock=self.clock).start(OWNER, "Olive")
        self.outside = FakeProviders(self.clock)
        self.site = Site(self.settings, clock=self.clock, transport=self.outside.transport)

    def clock(self) -> float:
        return self.time

    def access(self, test) -> Access:
        store = SqliteStore(self.settings.folder / "access.db")
        test.addCleanup(store.close)
        return Access(store, via="test", clock=self.clock, rules=self.settings.rules)

    def invite(self, test, email: str) -> str:
        access = self.access(test)
        return SignIn(access, self.settings.lengths).invite(access.act_as(OWNER), email)

    def browser(self, address: str = "192.0.2.1") -> "Browser":
        return Browser(self, address)


class Browser:
    def __init__(self, server: Server, address: str):
        self.server, self.address, self.cookies = server, address, httpx2.Cookies()

    def request(self, method: str, path: str, *, headers: dict | None = None, **options) -> httpx2.Response:
        async def send() -> httpx2.Response:
            transport = httpx2.ASGITransport(self.server.site, client=(self.address, 1))
            async with httpx2.AsyncClient(
                transport=transport, base_url=self.server.settings.url, cookies=self.cookies
            ) as client:
                reply = await client.request(method, path, headers=headers, **options)
                self.cookies = client.cookies
                return reply

        return asyncio.run(send())

    def get(self, path: str, **query) -> httpx2.Response:
        return self.request("GET", path, params=query or None)

    def post(self, path: str, body: object = None, **headers: str) -> httpx2.Response:
        ours = {"Origin": self.server.settings.url, "X-Dailies": "1", "Content-Type": "application/json"}
        ours |= {name.replace("_", "-"): value for name, value in headers.items()}
        return self.request("POST", path, content=json.dumps(body or {}), headers=ours)

    def start(self, provider: str = "github", invite: str = "") -> dict:
        reply = self.post("/api/sign-in", dict(provider=provider, invite=invite))
        query = parse_qs(urlsplit(reply.json()["address"]).query)
        self.server.outside.nonce = query.get("nonce", [""])[0]
        return query

    def sign_in(self, email: str, id: int, provider: str = "github", invite: str = "") -> httpx2.Response:
        self.server.outside.account = dict(id=id, emails=[(email, True)])
        query = self.start(provider, invite)
        return self.get(f"/sign-in/{provider}", state=query["state"][0], code="code")

    def add_passkey(self, device: Authenticator, name: str = "Phone") -> httpx2.Response:
        offer = self.post("/api/passkey/offer").json()
        body = dict(step=offer["step"], name=name, credential=device.create(offer["options"]))
        return self.post("/api/passkey/add", body)

    def confirm(self, device: Authenticator) -> httpx2.Response:
        asked = self.post("/api/passkey/ask").json()
        return self.post(
            "/api/passkey/use", dict(step=asked["step"], credential=device.get(asked["options"]))
        )
