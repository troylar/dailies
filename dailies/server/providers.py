"""Google and GitHub sign-in with Authlib and joserfc. Each flow uses state, PKCE and, for Google, a nonce."""

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx2
from authlib.integrations.httpx_client import OAuth2Client
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

from ..tracker import Error, require
from .settings import Provider
from .sign_in import Profile

FAILED = "Sign-in did not work. Start again."
TIMEOUT = 10


@dataclass(frozen=True)
class Endpoints:
    authorize: str
    token: str
    scope: str


ENDPOINTS = {
    "google": Endpoints(
        "https://accounts.google.com/o/oauth2/v2/auth",
        "https://oauth2.googleapis.com/token",
        "openid email",
    ),
    "github": Endpoints(
        "https://github.com/login/oauth/authorize",
        "https://github.com/login/oauth/access_token",
        "user:email",
    ),
}
GOOGLE_KEYS = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ["https://accounts.google.com", "accounts.google.com"]
GITHUB_API = "https://api.github.com"


def _addresses(found: list[str]) -> frozenset[str]:
    """Keep plain addresses only, since lower case turns a few other letters into plain ones."""
    return frozenset(address.lower() for address in found if address.isascii())


class Providers:
    def __init__(
        self,
        chosen: dict[str, Provider],
        url: str,
        *,
        transport: httpx2.BaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self.chosen, self.url, self.transport, self.clock = chosen, url, transport, clock

    def _client(self, name: str) -> OAuth2Client:
        require(name in self.chosen, "That way to sign in is turned off.")
        provider = self.chosen[name]
        return OAuth2Client(
            provider.client_id,
            provider.client_secret,
            scope=ENDPOINTS[name].scope,
            redirect_uri=f"{self.url}/sign-in/{name}",
            code_challenge_method="S256",
            transport=self.transport,
            timeout=TIMEOUT,
        )

    def start(self, name: str) -> tuple[str, dict]:
        """Return the provider's address to open, and what to keep until the browser comes back."""
        kept = dict(
            provider=name,
            state=secrets.token_urlsafe(32),
            verifier=secrets.token_urlsafe(48),
            nonce=secrets.token_urlsafe(32),
        )
        extra = dict(nonce=kept["nonce"], prompt="select_account") if name == "google" else {}
        with self._client(name) as client:
            address, _ = client.create_authorization_url(
                ENDPOINTS[name].authorize, state=kept["state"], code_verifier=kept["verifier"], **extra
            )
        return address, kept

    def finish(self, name: str, kept: dict, state: str, code: str) -> Profile:
        """Exchange the returned code for the account's permanent ID and verified addresses."""
        require(
            kept["provider"] == name
            and code
            and secrets.compare_digest(kept["state"].encode(), state.encode()),
            FAILED,
        )
        try:
            with self._client(name) as client:
                token = client.fetch_token(ENDPOINTS[name].token, code=code, code_verifier=kept["verifier"])
                return (
                    self._google(client, token, kept["nonce"]) if name == "google" else self._github(client)
                )
        except Error:
            raise
        except Exception as exc:
            # Provider errors can quote codes and tokens, so say nothing about them.
            raise Error(FAILED) from exc

    def _google(self, client: OAuth2Client, token: dict, nonce: str) -> Profile:
        keys = client.request("GET", GOOGLE_KEYS, withhold_token=True).raise_for_status().json()
        try:
            claims = jwt.decode(token["id_token"], KeySet.import_key_set(keys), algorithms=["RS256"]).claims
            jwt.JWTClaimsRegistry(
                now=int(self.clock()),
                leeway=60,
                iss=dict(essential=True, values=GOOGLE_ISSUERS),
                aud=dict(essential=True, value=self.chosen["google"].client_id),
                exp=dict(essential=True),
                nonce=dict(essential=True, value=nonce),
                sub=dict(essential=True),
            ).validate(claims)
        except (JoseError, KeyError, ValueError) as exc:
            raise Error(FAILED) from exc
        verified = claims.get("email_verified") is True and isinstance(claims.get("email"), str)
        return Profile("google", str(claims["sub"]), _addresses([claims["email"]] if verified else []))

    def _github(self, client: OAuth2Client) -> Profile:
        headers = {"Accept": "application/vnd.github+json"}
        account = client.get(f"{GITHUB_API}/user", headers=headers).raise_for_status().json()
        found = client.get(f"{GITHUB_API}/user/emails", headers=headers).raise_for_status().json()
        require(type(account.get("id")) is int, FAILED)
        verified = [row["email"] for row in found if row.get("verified") is True]
        return Profile("github", str(account["id"]), _addresses(verified))
