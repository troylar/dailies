"""Passkey prompts and checks with py_webauthn. The device must verify the person, for example by touch."""

import json

import webauthn
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from .sign_in import SignIn

REQUIRED = UserVerificationRequirement.REQUIRED


class Passkeys:
    def __init__(self, sign_in: SignIn, host: str, url: str):
        self.sign_in, self.host, self.url = sign_in, host, url

    def _known(self, caller) -> list[PublicKeyCredentialDescriptor]:
        return [
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(key.id))
            for key in self.sign_in.passkeys(caller)
        ]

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
            exclude_credentials=self._known(caller),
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
        options = webauthn.generate_authentication_options(
            rp_id=self.host, allow_credentials=self._known(caller), user_verification=REQUIRED
        )
        return self._step(caller, "passkey.use", options)

    def confirm(self, caller, step: str, credential: dict) -> None:
        challenge = self._challenge(caller, "passkey.use", step)
        known = {key.id: key for key in self.sign_in.passkeys(caller)}
        key = known.get(credential.get("id"))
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
