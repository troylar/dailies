"""Inspect explicit, pinned local documents. No installation or network access."""

import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

from . import artifacts, policy, privacy, rollouts, sharing
from .tracker import Error, require

MAX_BUNDLE = 2 * 1024 * 1024
PORTABLE = "dailies.passive-kit.v1"


def register(sub):
    review = sub.add_parser("kit-review", help="Verify a portable passive kit without opening a workspace")
    review.add_argument("file")
    review.add_argument("--project", required=True)
    review.add_argument("--preview")
    review.add_argument("--withdrawn", action="append", default=[], metavar="SHA256")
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


def command(store, key, opts, as_json):
    output = opts["export"]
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
        body = rollouts.encoded(bundle)
        require(len(body) <= MAX_BUNDLE, "Kit bundle exceeds 2 MiB.")
        rollouts.private_file(path, lambda temporary: temporary.write_bytes(body))
        result.update(file=str(path), bundle_digest=hashlib.sha256(body).hexdigest())
    show(result, as_json)


def show(result, as_json):
    if as_json:
        print(json.dumps(result))
        return
    print(NOTICE)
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


def review(file, project, preview, withdrawn, expect, as_json):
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
