"""Inspect explicit, pinned local documents. No installation or network access."""

import json
import re
from datetime import datetime, timezone

from . import artifacts, policy, privacy, sharing
from .tracker import Error, require

NOTICE = "Local comparison only. Publisher, authorization and revocation freshness unverified. Nothing installed."


def document(db, key, item, withdrawn):
    require(item and item.get("pin"), "Select a pinned attachment on this issue.")
    require(item["sha256"] not in withdrawn, "Withdrawn content.")
    require(0 < item["bytes"] <= 32768, "Choose a text document up to 32 KiB.")
    try:
        text = artifacts.verified(db, key, item["id"]).decode("utf-8").replace("\r\n", "\n")
    except UnicodeError:
        raise Error("Expected UTF-8 text.") from None
    require(all(c.isprintable() or c in "\n\t" for c in text), "Unsupported control characters.")
    privacy.screen(text, "kit document")
    return text


def inspect(store, key, manifest, withdrawn, preview):
    require(all(re.fullmatch("[0-9a-f]{64}", d) for d in withdrawn), "Expected lowercase SHA-256 digests.")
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
            notice=NOTICE, project=project, manifest=manifest, expires=str(expires), resources=entries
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
            if preview == slot:
                report["text"] = text
        require(preview is None or "text" in report, "Unknown kit resource.")
        return report


def command(store, key, opts, as_json):
    result = inspect(store, key, opts["manifest"], opts["withdrawn"], opts["preview"])
    if as_json:
        print(json.dumps(result))
        return
    print(NOTICE)
    print("Local kit ·", result["project"], "· expires", result["expires"], "UTC")
    for item in result["resources"]:
        print(item["slot"], item["type"], item["status"], item["revision"], item["sha256"])
    if "text" in result:
        print("Untrusted document")
        for line in result["text"].splitlines():
            print("│", line)
