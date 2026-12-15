"""Inspect explicit, pinned local documents. No installation or network access."""

import hashlib
import json
import os
import re
import stat
from datetime import date, datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from . import artifacts, policy, privacy, rollouts, sharing
from .tracker import Error, require

MAX_BUNDLE = 2 * 1024 * 1024
PORTABLE = "dailies.passive-kit.v1"
SIGNATURE = "dailies.passive-kit.signature.v1"
SIGNING_DOMAIN = SIGNATURE.encode("ascii") + b"\0"


def register(sub):
    review = sub.add_parser("kit-review", help="Verify a portable passive kit without opening a workspace")
    review.add_argument("file")
    review.add_argument("--project", required=True)
    review.add_argument("--preview")
    review.add_argument("--withdrawn", action="append", default=[], metavar="SHA256")
    review.add_argument(
        "--trust", metavar="PUBLIC_KEY", help="require a signature from this exact Ed25519 key"
    )
    review.add_argument("--expect", metavar="SHA256", help="expected exact bundle digest")
    review.add_argument("--json", action="store_true")


NOTICE = "Local comparison only. Publisher, authorization and revocation freshness unverified. Nothing installed."


def document(db, key, item, withdrawn):
    require(item and item.get("pin"), "Select a pinned attachment on this issue.")
    require(item["sha256"] not in withdrawn, "Withdrawn content.")
    require(0 < item["bytes"] <= 32768, "Choose a text document up to 32 KiB.")
    try:
        text = artifacts.verified(db, key, item["id"]).decode("utf-8")
    except UnicodeError:
        raise Error("Expected UTF-8 text.") from None
    validate_text(text)
    return text


def validate_text(text):
    require(
        all(c.isprintable() or c in "\n\t" for c in text.replace("\r\n", "\n")),
        "Unsupported control characters.",
    )
    privacy.screen(text, "kit document")


def validate_withdrawn(withdrawn):
    require(all(re.fullmatch("[0-9a-f]{64}", d) for d in withdrawn), "Expected lowercase SHA-256 digests.")


def inspect(store, key, manifest, withdrawn, preview, *, collect=None):
    validate_withdrawn(withdrawn)
    with store.db as db:
        db.execute("BEGIN")
        sharing.permit(store)
        items = {i["id"]: i for i in artifacts.listing(db, key)}
        raw = document(db, key, items.get(manifest), withdrawn)
        try:
            spec = policy.load_yaml(raw)
        except (policy.ConfigError, OverflowError):
            raise Error("Invalid kit YAML.") from None
        require(
            isinstance(spec, dict)
            and set(spec) == {"version", "project", "expires", "resources"}
            and type(spec["version"]) is int
            and spec["version"] == 1,
            "Expected a version 1 kit.",
        )
        project = store.read(key).project
        require(spec["project"] == project, "Kit project mismatch.")
        expires = spec["expires"]
        today = datetime.fromtimestamp(store.clock(), timezone.utc).date()
        require(
            type(expires) is type(today) and today < expires,
            "Kit expired or missing an unquoted expiry date.",
        )
        resources = spec["resources"]
        require(isinstance(resources, dict) and 1 <= len(resources) <= 16, "Choose 1–16 resources.")
        files = set()
        entries = []
        report = dict(
            notice=NOTICE,
            project=project,
            manifest=manifest,
            expires=str(expires),
            resources=entries,
            manifest_sha256=items[manifest]["sha256"],
        )
        for slot, entry in resources.items():
            require(
                re.fullmatch("[a-z][a-z0-9-]{0,47}", slot)
                and isinstance(entry, dict)
                and set(entry) == {"type", "revision", "sha256"}
                and entry["type"] in ("guide", "checklist"),
                "Only named guides and checklists are supported.",
            )
            uid = entry["revision"]
            require(
                isinstance(uid, str) and uid in items and items[uid]["sha256"] == entry["sha256"],
                "Missing or mismatched revision.",
            )
            item = items[uid]
            require(
                item["file"] not in files and item["name"].lower().endswith((".txt", ".md")),
                "Conflicting pins or unsupported file type.",
            )
            files.add(item["file"])
            text = document(db, key, item, withdrawn)
            entries.append(dict(slot=slot, **entry, bytes=item["bytes"], status=item["status"]))
            if collect is not None:
                collect.append(dict(slot=slot, type=entry["type"], sha256=entry["sha256"], text=text))
            if preview == slot:
                report["text"] = text.replace("\r\n", "\n")
        require(preview is None or "text" in report, "Unknown kit resource.")
        return report


def sealing_key(file):
    path = Path(file).expanduser()
    owner_id = getattr(os, "getuid", None)
    require(owner_id, "Local signing needs POSIX private-key permissions.")
    owner = owner_id()
    original = path.lstat()
    message = "Choose an owner-only regular kit signing key."
    require(
        stat.S_ISREG(original.st_mode) and original.st_uid == owner and not original.st_mode & 0o077,
        message,
    )
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        require(
            stat.S_ISREG(opened.st_mode)
            and os.path.samestat(original, opened)
            and opened.st_uid == owner
            and not opened.st_mode & 0o077,
            message,
        )
        raw = stream.read(33)
    require(len(raw) == 32, "Invalid Ed25519 kit signing key.")
    return Ed25519PrivateKey.from_private_bytes(raw)


def seal(bundle, key):
    signature = key.sign(SIGNING_DOMAIN + rollouts.encoded(bundle))
    return dict(format=SIGNATURE, bundle=bundle, signature=signature.hex())


def unseal(envelope, trust, withdrawn):
    if not (isinstance(envelope, dict) and envelope.get("format") == SIGNATURE):
        require(not trust, "A trusted key requires a signed kit.")
        return envelope, None
    require(
        trust and re.fullmatch("[0-9a-f]{64}", trust), "Supply the trusted Ed25519 public key with --trust."
    )
    require(
        envelope.keys() == {"format", "bundle", "signature"}
        and isinstance(envelope["bundle"], dict)
        and isinstance(envelope["signature"], str)
        and re.fullmatch("[0-9a-f]{128}", envelope["signature"]),
        "Invalid kit signature envelope.",
    )
    key = bytes.fromhex(trust)
    signer = hashlib.sha256(key).hexdigest()
    require(signer not in withdrawn, "Withdrawn kit signing key.")
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(
            bytes.fromhex(envelope["signature"]), SIGNING_DOMAIN + rollouts.encoded(envelope["bundle"])
        )
    except (ValueError, InvalidSignature, RecursionError) as exc:
        raise Error("Kit signature verification failed.") from exc
    return envelope["bundle"], signer


def command(store, key, opts, as_json):
    output = opts["export"]
    signing = opts["signing_key"]
    require(not signing or output, "Use --signing-key with --export.")
    require(not output or not opts["preview"], "Export and preview separately.")
    entries = [] if output else None
    result = inspect(store, key, opts["manifest"], opts["withdrawn"], opts["preview"], collect=entries)
    if output:
        path = Path(output).expanduser()
        require(path.suffix.lower() == ".json", "Choose a new .json bundle file.")
        bundle = dict(
            format=PORTABLE,
            project=result["project"],
            expires=result["expires"],
            resources=entries,
            manifest_sha256=result["manifest_sha256"],
        )
        if signing:
            key = sealing_key(signing)
            bundle = seal(bundle, key)
            result["signer_digest"] = hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()
        body = rollouts.encoded(bundle)
        require(len(body) <= MAX_BUNDLE, "Kit bundle exceeds 2 MiB.")
        rollouts.private_file(path, lambda temporary: temporary.write_bytes(body))
        result.update(file=str(path), bundle_digest=hashlib.sha256(body).hexdigest())
    show(result, as_json)


def show(result, as_json):
    if as_json:
        print(json.dumps(result))
        return
    print(result["notice"])
    if result.get("signer_digest"):
        print("Signing key SHA-256", result["signer_digest"])
    print("Local kit ·", result["project"], "· expires", result["expires"], "UTC")
    if result.get("file"):
        print("Saved", result["file"])
    if result.get("bundle_digest"):
        print("Bundle SHA-256", result["bundle_digest"])
    for item in result["resources"]:
        print(
            item["slot"],
            item["type"],
            item.get("status", "verified bytes"),
            item.get("revision", ""),
            item["sha256"],
        )
    if "text" in result:
        print("Untrusted document")
        for line in result["text"].splitlines():
            print("│", line)


def review(file, project, preview, withdrawn, expect, trust, as_json):
    validate_withdrawn(withdrawn)
    with Path(file).expanduser().open("rb") as stream:
        body = stream.read(MAX_BUNDLE + 1)
    require(len(body) <= MAX_BUNDLE, "Kit bundle exceeds 2 MiB.")
    bundle_digest = hashlib.sha256(body).hexdigest()
    require(not expect or expect == bundle_digest, "Kit bundle digest mismatch.")
    require(bundle_digest not in withdrawn, "Withdrawn kit bundle.")
    try:
        bundle = json.loads(body.decode("utf-8"), object_pairs_hook=policy.unique_object)
    except (ValueError, RecursionError) as exc:
        raise Error("Invalid UTF-8 kit JSON.") from exc
    bundle, signer = unseal(bundle, trust, withdrawn)
    require(
        isinstance(bundle, dict)
        and bundle.keys() == {"format", "project", "expires", "resources", "manifest_sha256"}
        and bundle["format"] == PORTABLE
        and bundle["project"] == project
        and policy.label(project)
        and isinstance(bundle["manifest_sha256"], str)
        and re.fullmatch("[0-9a-f]{64}", bundle["manifest_sha256"]),
        "Unexpected kit format or project.",
    )
    require(bundle["manifest_sha256"] not in withdrawn, "Withdrawn kit manifest.")
    try:
        expires = date.fromisoformat(bundle["expires"])
    except (ValueError, TypeError) as exc:
        raise Error("Invalid kit expiry.") from exc
    require(expires > datetime.now(timezone.utc).date(), "Kit bundle expired.")
    entries = bundle["resources"]
    require(isinstance(entries, list) and 1 <= len(entries) <= 16, "Choose 1–16 resources.")
    seen = set()
    results = []
    result = dict(
        project=project, expires=str(expires), notice=NOTICE, bundle_digest=bundle_digest, resources=results
    )
    if signer:
        result["signer_digest"] = signer
        result["notice"] = (
            "Signature verified with the supplied key. Check project authority and current withdrawals."
        )
    for item in entries:
        require(
            isinstance(item, dict)
            and item.keys() == {"slot", "type", "sha256", "text"}
            and isinstance(item["slot"], str)
            and re.fullmatch("[a-z][a-z0-9-]{0,47}", item["slot"])
            and item["slot"] not in seen
            and item["type"] in ("guide", "checklist")
            and isinstance(item["text"], str),
            "Only distinct, named guides and checklists are supported.",
        )
        seen.add(item["slot"])
        try:
            content = item["text"].encode("utf-8")
        except UnicodeEncodeError as exc:
            raise Error("Expected UTF-8 text.") from exc
        require(0 < len(content) <= 32768, "Choose a text document up to 32 KiB.")
        digest = hashlib.sha256(content).hexdigest()
        require(digest == item["sha256"] and digest not in withdrawn, "Changed or withdrawn kit resource.")
        validate_text(item["text"])
        results.append(dict(slot=item["slot"], type=item["type"], sha256=digest, bytes=len(content)))
        if preview == item["slot"]:
            result["text"] = item["text"].replace("\r\n", "\n")
    require(preview is None or "text" in result, "Unknown kit resource.")
    show(result, as_json)
