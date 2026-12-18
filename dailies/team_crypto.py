"""Encrypt a signed summary once and wrap its content key for each recipient."""

import base64
import hashlib
import json
import os
import re
from pathlib import Path
from typing import NamedTuple

from cryptography.exceptions import InvalidSignature, InvalidTag, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import policy, rollouts
from .kits import private_key_bytes
from .tracker import Error, require

FORMAT = "dailies.team.encrypted.xwing.v1"
MAX_RECIPIENTS = 64
KEY_BYTES = 96
PUBLIC_BYTES = 1216
WRAP_BYTES = 1168
CONTEXT = FORMAT.encode() + b"\0"


class PublisherHeader(NamedTuple):
    source: str
    revision: int
    exchange: str


def primitives():
    try:
        from cryptography.hazmat.primitives.asymmetric import mlkem, x25519
        from cryptography.hazmat.primitives.hpke import (
            AEAD,
            KDF,
            KEM,
            MLKEM768X25519PrivateKey,
            MLKEM768X25519PublicKey,
            Suite,
        )

        suite = Suite(KEM.MLKEM768_X25519, KDF.HKDF_SHA256, AEAD.AES_256_GCM)
    except (ImportError, UnsupportedAlgorithm) as exc:
        raise Error(
            "Encrypted team folders require the Dailies encrypted-team extra and ML-KEM support."
        ) from exc
    return suite, mlkem, x25519, MLKEM768X25519PrivateKey, MLKEM768X25519PublicKey


def pack(raw):
    return base64.b64encode(raw).decode("ascii")


def unpack(value, size, *, exact=True):
    require(isinstance(value, str) and len(value) <= 4 * ((size + 2) // 3), "Invalid encrypted team bytes.")
    raw = base64.b64decode(value, validate=True)
    require(len(raw) == size if exact else len(raw) <= size, "Invalid encrypted team field size.")
    return raw


def fingerprint(raw):
    return hashlib.sha256(raw).hexdigest()


def public_bytes(mlkem_key, x25519_key):
    return mlkem_key.public_key().public_bytes_raw() + x25519_key.public_key().public_bytes_raw()


def keygen(file):
    rollouts.key_owner()
    _, mlkem, x25519, _, _ = primitives()
    ml, x = mlkem.MLKEM768PrivateKey.generate(), x25519.X25519PrivateKey.generate()
    raw = public_bytes(ml, x)
    rollouts.private_file(
        file, lambda path: path.write_bytes(ml.private_bytes_raw() + x.private_bytes_raw())
    )
    return {"public_key": pack(raw), "recipient": fingerprint(raw)}


def recipient_key(file):
    suite, mlkem, x25519, private, _ = primitives()
    raw = private_key_bytes(file, KEY_BYTES)
    require(len(raw) == KEY_BYTES, "Invalid team recipient key file.")
    ml = mlkem.MLKEM768PrivateKey.from_seed_bytes(raw[:64])
    x = x25519.X25519PrivateKey.from_private_bytes(raw[64:])
    return suite, private(ml, x), fingerprint(public_bytes(ml, x))


def recipient_list(file):
    from .team import read_regular

    suite, mlkem, x25519, _, public = primitives()
    try:
        values = policy.load_yaml(read_regular(Path(file).expanduser(), 128 * 1024).decode("utf-8"))
    except (UnicodeError, policy.ConfigError) as exc:
        raise Error("Invalid encrypted team recipient YAML.") from exc
    require(isinstance(values, list) and 0 < len(values) <= MAX_RECIPIENTS, "Choose 1–64 team recipients.")
    keys = {}
    for value in values:
        raw = unpack(value, PUBLIC_BYTES)
        identifier = fingerprint(raw)
        require(identifier not in keys, "Duplicate team recipient.")
        keys[identifier] = public(
            mlkem.MLKEM768PublicKey.from_public_bytes(raw[:1184]),
            x25519.X25519PublicKey.from_public_bytes(raw[1184:]),
        )
    return suite, keys


def header_bytes(header):
    return CONTEXT + b"header\0" + rollouts.encoded(header)


def seal(bundle, signing_key, recipients):
    suite, keys = recipients
    doc = bundle["snapshot"]
    header = dict(source=doc["source"], revision=doc["revision"], exchange=bundle["exchange"])
    aad = header_bytes(header)
    nonce = os.urandom(12)
    key = AESGCM.generate_key(bit_length=256)
    ciphertext = AESGCM(key).encrypt(nonce, rollouts.encoded(bundle), aad)
    wraps = {
        identifier: pack(suite.encrypt(key, recipient, info=aad + bytes.fromhex(identifier)))
        for identifier, recipient in keys.items()
    }
    body = dict(
        format=FORMAT, header=header, nonce=pack(nonce), ciphertext=pack(ciphertext), recipients=wraps
    )
    return dict(body, signature=signing_key.sign(signed_body(body)).hex())


def signed_body(body):
    return CONTEXT + b"signature\0" + rollouts.encoded(body)


def verify(envelope, exchange, publishers):
    require(
        isinstance(envelope, dict)
        and set(envelope) == {"format", "header", "nonce", "ciphertext", "recipients", "signature"}
        and envelope["format"] == FORMAT
        and isinstance(envelope["signature"], str)
        and re.fullmatch("[0-9a-f]{128}", envelope["signature"]),
        "Expected an authenticated encrypted team snapshot.",
    )
    header = envelope["header"]
    require(
        isinstance(header, dict)
        and set(header) == {"source", "revision", "exchange"}
        and isinstance(header["source"], str)
        and type(header["revision"]) is int
        and 0 < header["revision"] < 2**53
        and header["exchange"] == exchange
        and header["source"] in publishers,
        "Encrypted team snapshot is outside the trusted exchange.",
    )
    wraps = envelope["recipients"]
    require(
        isinstance(wraps, dict)
        and 0 < len(wraps) <= MAX_RECIPIENTS
        and all(re.fullmatch("[0-9a-f]{64}", key) for key in wraps),
        "Invalid encrypted team recipient slots.",
    )
    body = {key: value for key, value in envelope.items() if key != "signature"}
    try:
        Ed25519PublicKey.from_public_bytes(publishers[header["source"]]).verify(
            bytes.fromhex(envelope["signature"]), signed_body(body)
        )
    except InvalidSignature as exc:
        raise Error("Encrypted team snapshot signature failed.") from exc
    return PublisherHeader(**header)


def open_bundle(envelope, header, recipient, limit):
    suite, private, identifier = recipient
    if identifier not in envelope["recipients"]:
        return None
    aad = header_bytes(header._asdict())
    try:
        key = suite.decrypt(
            unpack(envelope["recipients"][identifier], WRAP_BYTES),
            private,
            info=aad + bytes.fromhex(identifier),
        )
        require(len(key) == 32, "Invalid encrypted team content key.")
        plaintext = AESGCM(key).decrypt(
            unpack(envelope["nonce"], 12), unpack(envelope["ciphertext"], limit, exact=False), aad
        )
        bundle = json.loads(plaintext, object_pairs_hook=policy.unique_object)
    except (InvalidTag, ValueError, RecursionError) as exc:
        raise Error("Encrypted team snapshot could not be opened.") from exc
    require(
        isinstance(bundle, dict)
        and isinstance(bundle.get("snapshot"), dict)
        and bundle.get("exchange") == header.exchange
        and bundle["snapshot"].get("source") == header.source
        and bundle["snapshot"].get("revision") == header.revision,
        "Encrypted team snapshot header mismatch.",
    )
    return bundle
