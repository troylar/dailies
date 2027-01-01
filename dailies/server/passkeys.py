"""Passkey prompts and checks with py_webauthn. The device must verify the person, for example by touch."""

import json

import webauthn
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url, decode_credential_public_key
from webauthn.helpers.cose import COSEAlgorithmIdentifier as Algorithm
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from ..tracker import require
from .sign_in import SignIn
from .store import Passkey

REQUIRED = UserVerificationRequirement.REQUIRED
# The device takes the first one that it supports. ML-DSA is the post-quantum signature of FIPS 204.
QUANTUM = [Algorithm.ML_DSA_65, Algorithm.ML_DSA_87, Algorithm.ML_DSA_44]
ORDINARY = [
    Algorithm.ECDSA_SHA_384,
    Algorithm.EDDSA,
    Algorithm.ECDSA_SHA_256,
    Algorithm.RSASSA_PKCS1_v1_5_SHA_256,
]


def post_quantum(key: Passkey) -> bool:
    try:
        return decode_credential_public_key(key.public_key).alg in QUANTUM
    except (WebAuthnException, ValueError, LookupError, TypeError, AttributeError):
        return False  # A damaged key never works, and must not hide the others.


class Passkeys:
    def __init__(self, sign_in: SignIn, host: str, url: str, *, quantum_only: bool = False):
        self.sign_in, self.host, self.url, self.quantum_only = sign_in, host, url, quantum_only
        self.algorithms = QUANTUM if quantum_only else QUANTUM + ORDINARY

    def state(self, caller) -> dict:
        """Describe the session, and which of the person's passkeys are post-quantum."""
        usable = self._usable(caller)
        keys = [
            dict(name=key.name, created=key.created, post_quantum=post_quantum(key), accepted=key in usable)
            for key in self.sign_in.passkeys(caller)
        ]
        return self.sign_in.state(caller) | dict(passkeys=keys)

    def _usable(self, caller) -> list[Passkey]:
        keys = self.sign_in.passkeys(caller)
        return [key for key in keys if post_quantum(key)] if self.quantum_only else keys

    @staticmethod
    def _named(keys: list[Passkey]) -> list[PublicKeyCredentialDescriptor]:
        return [PublicKeyCredentialDescriptor(id=base64url_to_bytes(key.id)) for key in keys]

    def _step(self, caller, kind: str, options) -> dict:
        challenge = bytes_to_base64url(options.challenge)
        step = self.sign_in.begin(kind, challenge=challenge, session=caller.session)
        return dict(step=step, options=json.loads(webauthn.options_to_json(options)))

    def _challenge(self, caller, kind: str, step: str) -> bytes | None:
        """A challenge belongs to the session that asked for it."""
        kept = self.sign_in.finish(kind, step)
        return base64url_to_bytes(kept["challenge"]) if kept["session"] == caller.session else None

    def offer(self, caller) -> dict:
        person = self.sign_in.check_may_add(caller)
        options = webauthn.generate_registration_options(
            rp_id=self.host,
            rp_name="Dailies",
            user_id=person.id.encode(),
            user_name=person.email,
            user_display_name=person.name,
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.PREFERRED, user_verification=REQUIRED
            ),
            exclude_credentials=self._named(self.sign_in.passkeys(caller)),
            supported_pub_key_algs=self.algorithms,
        )
        return self._step(caller, "passkey.add", options)

    def add(self, caller, step: str, credential: dict, name: str) -> None:
        challenge = self._challenge(caller, "passkey.add", step)
        if challenge is None:
            self.sign_in.fail_passkey(caller, "step belongs to another session")
        try:
            made = webauthn.verify_registration_response(
                credential=credential,
                expected_challenge=challenge,
                expected_rp_id=self.host,
                expected_origin=self.url,
                require_user_verification=True,
                supported_pub_key_algs=self.algorithms,
            )
        except (WebAuthnException, ValueError, KeyError, TypeError):
            self.sign_in.fail_passkey(caller, "new passkey not confirmed")
        self.sign_in.add_passkey(
            caller,
            bytes_to_base64url(made.credential_id),
            made.credential_public_key,
            made.sign_count,
            name,
        )

    def ask(self, caller) -> dict:
        usable = self._usable(caller)
        require(
            usable or not self.sign_in.passkeys(caller),
            "This server now needs a post-quantum passkey, and yours is an ordinary one. With a device that "
            "can make one, use a new invite from another owner or dailies-server person invite. Otherwise "
            "set passkeys.post_quantum to prefer and restart the server.",
        )
        options = webauthn.generate_authentication_options(
            rp_id=self.host, allow_credentials=self._named(usable), user_verification=REQUIRED
        )
        return self._step(caller, "passkey.use", options)

    def confirm(self, caller, step: str, credential: dict) -> None:
        challenge = self._challenge(caller, "passkey.use", step)
        known = {key.id: key for key in self._usable(caller)}
        name = credential.get("id")
        key = known.get(name) if isinstance(name, str) else None
        if challenge is None or key is None:
            self.sign_in.fail_passkey(caller, "unknown passkey or another session's step")
        try:
            used = webauthn.verify_authentication_response(
                credential=credential,
                expected_challenge=challenge,
                expected_rp_id=self.host,
                expected_origin=self.url,
                credential_public_key=key.public_key,
                credential_current_sign_count=key.count,
                require_user_verification=True,
            )
        except (WebAuthnException, ValueError, KeyError, TypeError):
            self.sign_in.fail_passkey(caller, "passkey not confirmed")
        self.sign_in.confirm(caller, key.id, used.new_sign_count)
