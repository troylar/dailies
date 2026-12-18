"""An offline, single-purpose retirement proposal. Authority is always supplied locally."""

import hashlib
import json
import re
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import kits, policy, rollouts, team
from .tracker import Error, require

DOMAIN = b"dailies.team.retirement.v1\0"
KEY = re.compile("[0-9a-f]{64}")
ML_FORMAT = "dailies.team.retirement.mldsa65.v1"
ML_PIN = re.compile("mldsa65:[0-9a-f]{64}")


def _provider():
    from cryptography.hazmat.primitives.asymmetric import mldsa

    return mldsa


@contextmanager
def _ml_dsa():
    try:
        yield _provider()
    except (ImportError, UnsupportedAlgorithm) as exc:
        raise Error("ML-DSA-65 requires the encrypted-team extra and a supported provider.") from exc


def _pin(raw: bytes) -> str:
    return "mldsa65:" + hashlib.sha256(raw).hexdigest()


def generate(file: str) -> dict:
    """Use a typed private key so raw Ed25519 seeds cannot be mistaken for ML-DSA."""
    rollouts.key_owner()
    with _ml_dsa() as provider:
        key = provider.MLDSA65PrivateKey.generate()
        raw = key.private_bytes(
            serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        rollouts.private_file(file, lambda path: path.write_bytes(raw))
        return {"authority": _pin(key.public_key().public_bytes_raw())}


def _ml_sign(file: str, body: dict) -> tuple[dict, str]:
    message = "Choose a dedicated ML-DSA-65 authority file from team-notice-keygen."
    with _ml_dsa() as provider:
        raw = kits.private_key_bytes(file, 4096)
        require(len(raw) <= 4096, message)
        try:
            key = serialization.load_der_private_key(raw, None)
        except (TypeError, ValueError) as exc:
            raise Error(message) from exc
        require(isinstance(key, provider.MLDSA65PrivateKey), message)
        public = key.public_key().public_bytes_raw()
        signature = key.sign(rollouts.encoded(body), ML_FORMAT.encode())
        return dict(body=body, authority=public.hex(), signature=signature.hex()), _pin(public)


def today() -> date:
    return datetime.now(timezone.utc).date()


def validate(exchange: str, public_key: str, expires: date) -> None:
    require(team.EXCHANGE.fullmatch(exchange), "Choose a lowercase exchange name.")
    require(KEY.fullmatch(public_key), "Expected a lowercase publisher public key.")
    require(expires > today(), "Retirement notice expired. Request a current decision.")


def _body(exchange: str, public_key: str, expires: date, ml: bool) -> dict:
    return dict(
        format=ML_FORMAT if ml else "dailies.team.retirement.v1",
        exchange=exchange,
        public_key=public_key,
        expires=expires.isoformat(),
    )


def sign(
    exchange: str,
    public_key: str,
    expires: date,
    signing_key: str | None,
    output: str,
    ml_dsa_key: str | None = None,
) -> dict:
    validate(exchange, public_key, expires)
    body = _body(exchange, public_key, expires, ml_dsa_key is not None)
    if ml_dsa_key is not None:
        envelope, authority = _ml_sign(ml_dsa_key, body)
    else:
        key = kits.sealing_key(signing_key)
        authority = key.public_key().public_bytes_raw().hex()
        require(authority != public_key, "Use a separate retirement authority.")
        signature = key.sign(DOMAIN + rollouts.encoded(body))
        envelope = dict(body=body, signature=signature.hex())
    raw = rollouts.encoded(envelope)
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
    require(
        authority and (KEY.fullmatch(authority) or ML_PIN.fullmatch(authority)),
        "Supply an independently trusted --authority.",
    )
    ml = authority.startswith("mldsa65:")
    invalid = "Invalid retirement notice. Check the file, exchange, authority type and trusted key."
    try:
        raw = team.read_regular(Path(file).expanduser(), 12288 if ml else 4096)
    except Error as exc:
        raise Error(invalid) from exc
    try:
        notice = json.loads(raw, object_pairs_hook=policy.unique_object)
        body = notice["body"]
        signature = notice["signature"]
        public_key = body["public_key"]
        expires = date.fromisoformat(body["expires"])
        expected = dict(body=_body(exchange, public_key, expires, ml), signature=signature)
        if ml:
            expected["authority"] = notice["authority"]
        if not (
            isinstance(public_key, str)
            and isinstance(signature, str)
            and len(signature) == (6618 if ml else 128)
            and re.fullmatch(r"[0-9a-f]+", signature)
            and raw == rollouts.encoded(expected)
        ):
            raise ValueError
        if ml:
            public = bytes.fromhex(notice["authority"])
            if _pin(public) != authority or public.hex() != notice["authority"]:
                raise ValueError
            with _ml_dsa() as provider:
                provider.MLDSA65PublicKey.from_public_bytes(public).verify(
                    bytes.fromhex(signature), rollouts.encoded(body), ML_FORMAT.encode()
                )
        else:
            key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(authority))
            key.verify(bytes.fromhex(signature), DOMAIN + rollouts.encoded(body))
    except Error:
        raise
    except (InvalidSignature, TypeError, KeyError, ValueError, RecursionError) as exc:
        raise Error(invalid) from exc
    validate(exchange, public_key, expires)
    require(authority != public_key, "Use a separate retirement authority.")
    return dict(
        public_key=public_key,
        authority=authority,
        expires=expires.isoformat(),
        notice_digest=hashlib.sha256(raw).hexdigest(),
    )
