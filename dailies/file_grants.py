"""Signed permissions and revision proofs for the disconnected quarantine broker."""

import hashlib
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature

from .team_notices import _ml_dsa
from .tracker import Error, require

GRANT = b"dailies.file-grant.v1"
REVISION = b"dailies.file-revision.v1"
INVALID = "Cannot verify file authorization."


def fingerprint(public: bytes) -> bytes:
    require(type(public) is bytes and len(public) == 1952, INVALID)
    return hashlib.sha256(public).digest()


@dataclass(frozen=True)
class Grant:
    """One local scope. A missing sender revokes all sends until a newer decision."""

    epoch: int
    expires: int  # exclusive Unix seconds, zero on revocation
    sender: bytes | None

    def message(self, scope: bytes) -> bytes:
        """Fixed-width signed fields. Empty sender denotes a revocation."""
        require(type(scope) is bytes and len(scope) == 32, INVALID)
        require(type(self.epoch) is int and 0 < self.epoch < 2**63, INVALID)
        require(type(self.expires) is int and 0 <= self.expires < 2**63, INVALID)
        require((self.sender is None) == (self.expires == 0), INVALID)
        if self.sender is not None:
            fingerprint(self.sender)
        return (
            scope + self.epoch.to_bytes(8, "big") + self.expires.to_bytes(8, "big") + (self.sender or b"")
        )

    def pin(self, scope: bytes) -> bytes:
        return hashlib.sha256(self.message(scope)).digest()

    def revision(self, scope: bytes, revision: bytes, digest: bytes) -> bytes:
        require(type(revision) is bytes and len(revision) == 32, INVALID)
        require(type(digest) is bytes and len(digest) == 32, INVALID)
        return self.pin(scope) + revision + digest


def verify(public: bytes, signature: bytes, message: bytes, context: bytes) -> None:
    """Require ML-DSA-65. Unsupported providers fail closed."""
    fingerprint(public)
    require(type(signature) is bytes and len(signature) == 3309, INVALID)
    with _ml_dsa() as provider:
        try:
            provider.MLDSA65PublicKey.from_public_bytes(public).verify(signature, message, context)
        except (InvalidSignature, ValueError) as exc:
            raise Error(INVALID) from exc
