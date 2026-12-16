"""An offline, single-purpose retirement proposal. Authority is always supplied locally."""

import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import kits, policy, rollouts, team
from .tracker import Error, require

DOMAIN = b"dailies.team.retirement.v1\0"
KEY = re.compile("[0-9a-f]{64}")


def today() -> date:
    return datetime.now(timezone.utc).date()


def validate(exchange: str, public_key: str, authority: str, expires: date) -> None:
    require(team.EXCHANGE.fullmatch(exchange), "Choose a lowercase exchange name.")
    require(KEY.fullmatch(public_key), "Expected a lowercase publisher public key.")
    require(authority != public_key, "Use a separate retirement authority.")
    require(expires > today(), "Retirement notice expired. Request a current decision.")


def _body(exchange: str, public_key: str, expires: date) -> dict:
    return dict(
        format="dailies.team.retirement.v1",
        exchange=exchange,
        public_key=public_key,
        expires=expires.isoformat(),
    )


def sign(exchange: str, public_key: str, expires: date, signing_key: str, output: str) -> dict:
    key = kits.sealing_key(signing_key)
    authority = key.public_key().public_bytes_raw().hex()
    validate(exchange, public_key, authority, expires)
    body = _body(exchange, public_key, expires)
    signature = key.sign(DOMAIN + rollouts.encoded(body))
    raw = rollouts.encoded(dict(body=body, signature=signature.hex()))
    rollouts.private_file(output, lambda path: path.write_bytes(raw))
    return dict(
        exchange=exchange,
        public_key=public_key,
        authority=authority,
        expires=expires.isoformat(),
        notice_digest=hashlib.sha256(raw).hexdigest(),
    )


def verify(file: str, exchange: str, authority: str | None) -> dict:
    """Only an exact, canonical notice from the expected authority may be previewed."""
    require(authority and KEY.fullmatch(authority), "Supply an independently trusted --authority.")
    raw = team.read_regular(Path(file).expanduser(), 4096)
    invalid = "Invalid retirement notice. Check the file, exchange and trusted authority."
    try:
        notice = json.loads(raw, object_pairs_hook=policy.unique_object)
        body = notice["body"]
        signature = notice["signature"]
        public_key = body["public_key"]
        expires = date.fromisoformat(body["expires"])
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(authority))
        key.verify(bytes.fromhex(signature), DOMAIN + rollouts.encoded(body))
    except (InvalidSignature, TypeError, KeyError, ValueError, RecursionError) as exc:
        raise Error(invalid) from exc
    expected = _body(exchange, public_key, expires)
    require(
        isinstance(public_key, str)
        and re.fullmatch("[0-9a-f]{128}", signature)
        and raw == rollouts.encoded(dict(body=expected, signature=signature)),
        invalid,
    )
    validate(exchange, public_key, authority, expires)
    return dict(
        public_key=public_key,
        authority=authority,
        expires=expires.isoformat(),
        notice_digest=hashlib.sha256(raw).hexdigest(),
    )
