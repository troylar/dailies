"""Signed, self-contained project policies. Only the publisher needs the private key."""

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from . import policy, projects
from .policy import check
from .tracker import require

FORMAT = "dailies.policy.v1"
MAX_SIZE = 1024 * 1024


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def private_file(path, write):
    """Expose only a finished file, never overwrite a previous key, rollout or backup."""
    path = Path(path).expanduser()
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder) / "output"
        tmp.touch(mode=0o600)
        write(tmp)
        os.link(tmp, path)


def key_owner() -> int:
    """Use the same platform requirement when creating and reading a private key."""
    getuid = getattr(os, "getuid", None)
    require(getuid, "Private keys require POSIX ownership checks. Use macOS or Linux.")
    return getuid()


def generate(path):
    key_owner()
    key = Ed25519PrivateKey.generate()
    private_file(path, lambda tmp: tmp.write_bytes(key.private_bytes_raw()))
    return {"public_key": key.public_key().public_bytes_raw().hex()}


def validate(body):
    check(
        set(body) == {"format", "project", "team", "rollout", "expires", "reason", "rules", "keep"}
        and body["format"] == FORMAT,
        "Unsupported policy package. Check your Dailies version.",
    )
    check(
        all(policy.label(body[k]) for k in ("project", "team", "reason")),
        "Missing project, team or reason.",
    )
    check(type(body["rollout"]) is int and 0 < body["rollout"] < 2**63, "Invalid rollout number.")
    check(type(body["expires"]) is int and 0 < body["expires"] <= 253402300799, "Invalid expiry.")
    check(
        isinstance(body["keep"], list)
        and all(isinstance(d, str) and re.fullmatch("[a-f0-9]{64}", d) for d in body["keep"]),
        "Expected a full pinned policy digest.",
    )
    policy.validate(body["rules"])
    check("review" in body["rules"], "Managed policies require a review gate.")


def sign(project, config, team, rollout, expires, reason, signing_key, output, keep):
    profile = policy.select(config, team)
    digest = profile.pop("digest")
    body = dict(
        format=FORMAT,
        project=project,
        team=profile.pop("team"),
        rules=profile,
        rollout=rollout,
        expires=int(datetime.combine(expires, datetime.min.time(), timezone.utc).timestamp()),
        reason=reason,
        keep=keep,
    )
    validate(body)
    check(body["expires"] > datetime.now(timezone.utc).timestamp(), "Choose a future expiry date.")
    path = Path(signing_key).expanduser()
    check(not path.stat().st_mode & 0o077, "Signing key must be private. Check its file permissions.")
    raw = path.read_bytes()
    check(len(raw) == 32, "Invalid Ed25519 signing key.")
    key = Ed25519PrivateKey.from_private_bytes(raw)
    package = encoded({"body": body, "signature": key.sign(encoded(body)).hex()})
    check(len(package) <= MAX_SIZE, "Policy exceeds 1 MiB.")
    private_file(output, lambda tmp: tmp.write_bytes(package))
    return {"project": project, "team": team, "rollout": rollout, "digest": digest, "file": str(output)}


def read_package(path):
    with Path(path).expanduser().open("rb") as stream:
        raw = stream.read(MAX_SIZE + 1)
    check(len(raw) <= MAX_SIZE, "Policy exceeds 1 MiB.")
    return raw


def verify(raw, public_key, project):
    try:
        package = json.loads(raw, object_pairs_hook=policy.unique_object)
        body = package["body"]
        check(isinstance(body, dict) and set(package) == {"body", "signature"}, "Invalid package.")
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key))
        key.verify(bytes.fromhex(package["signature"]), encoded(body))
    except (InvalidSignature, ValueError, TypeError, KeyError, RecursionError) as exc:
        raise policy.ConfigError(
            "Invalid policy package or signature. Check the file and trusted key."
        ) from exc
    check(body.get("project") == project, "Policy belongs to another project.")
    package["signature"] = bytes.fromhex(package["signature"]).hex()
    return package


def profile(body):
    return dict(body["rules"], team=body["team"], digest=hashlib.sha256(encoded(body["rules"])).hexdigest())


def enforce_baseline(base, candidate):
    """Allow additional work while retaining mandatory order, sources and scoring."""

    def includes(required, actual):
        return [name for name in actual if name in required] == required

    check(includes(base["stages"], candidate["stages"]), "Required stages are missing or reordered.")
    for lane, names in base.get("workflows", {}).items():
        check(includes(names, candidate.get("workflows", {}).get(lane, [])), "Required workflow changed.")
    from . import file_limits

    file_limits.baseline(base.get("attachments", {}), candidate.get("attachments", {}))
    from .preflight import enforce_baseline as enforce_preflight

    enforce_preflight(base.get("preflight", {}), candidate.get("preflight", {}))
    if review := base.get("review"):
        proposed = candidate["review"]
        check(proposed["stage"] == review["stage"], "Required gate moved.")
        check(
            not review.get("block_changes", True) or proposed.get("block_changes", True),
            "Changes must block.",
        )
        for name, rule in review["checks"].items():
            check(proposed["checks"].get(name) == rule, f"Required check changed or missing: {name}")


def current(db, project):
    row = db.execute(
        "SELECT state FROM policy_rollouts WHERE project=? ORDER BY rollout DESC LIMIT 1", (project,)
    ).fetchone()
    return json.loads(row[0]) if row else None


def summary(state, now):
    body = state["package"]["body"]
    rules = profile(body)
    return dict(
        project=body["project"],
        team=body["team"],
        rollout=body["rollout"],
        revision=rules["revision"],
        digest=rules["digest"],
        reason=body["reason"],
        expires=body["expires"],
        keep=body["keep"],
        baseline_digest=state["baseline"]["digest"] if state["baseline"] else None,
        stages=rules["stages"],
        review=rules["review"]["stage"],
        blocked_rollout=state.get("blocked_rollout"),
        hold=state["hold"] or ("Policy expired" if now >= body["expires"] else None),
    )


def managed(state, original=None):
    body = state["package"]["body"]
    rules = profile(body)
    if (
        original
        and "managed" in original
        and original["team"] == body["team"]
        and original["digest"] in body["keep"]
    ):
        rules = original
    return dict(rules, managed=dict(rollout=body["rollout"], expires=body["expires"], hold=state["hold"]))


def transition(feature, state, now):
    """Derive the next policy event without rewriting a plan or guessing a stage mapping."""
    rules = managed(state, feature.events[0].get("profile"))
    stages = [s["name"] for s in feature.delivery.stages]
    workflows = rules.get("workflows", {})
    # A previously held profile may already name a lane that was never installed.
    structure_changed = "managed" in feature.profile and any(
        lane not in feature.flows for lane in workflows
    )
    if (
        structure_changed
        or (stages and stages != rules["stages"])
        or any(
            lane in feature.flows and feature.flows[lane].names[: len(names)] != names
            for lane, names in workflows.items()
        )
    ):
        rules["managed"]["hold"] = (
            "Incompatible stages or workflow. Ask the maintainer for a compatible rollout."
        )
    check(now >= feature.events[-1]["at"], "Clock moved backwards. Check the system time.")
    event = dict(
        kind="policy",
        origin="Policy rollout",
        at=now,
        actor="dailies",
        user="",
        profile=rules,
        detail=f"Rollout {rules['managed']['rollout']} · {rules['team']} revision {rules['revision']}",
    )
    feature.apply(event)
    return event


def update_features(store, state, now, preview):
    counts = dict(open=0, held=0, delivered=0, pinned=0, passes_reset=0)
    body = state["package"]["body"]
    digest = profile(body)["digest"]
    keys = store.db.execute("SELECT feature FROM summaries WHERE project=?", (body["project"],)).fetchall()
    for (key,) in keys:
        f = store.read(key)
        if f.delivery.finished:
            counts["delivered"] += 1
            continue
        previous = policy.evaluate(f.profile, f.prs.values(), now)
        counts["passes_reset"] += int(bool(previous and previous["passed"]))
        event = transition(f, state, now)
        counts["open"] += 1
        counts["held"] += int(bool(f.profile["managed"]["hold"]))
        counts["pinned"] += int(f.profile["digest"] != digest)
        if not preview:
            store.append(f, [event])
    return counts


def replace_state(store, state, now):
    """Change the hold on an existing rollout without replacing its signed package."""
    body = state["package"]["body"]
    store.db.execute(
        "UPDATE policy_rollouts SET state=? WHERE project=? AND rollout=?",
        (json.dumps(state), body["project"], body["rollout"]),
    )
    return update_features(store, state, now, False)


def candidate_rules(db, body, floor, now):
    validate(body)
    check(body["expires"] > now, "Policy expired. Request a newer rollout.")
    rules = profile(body)
    if floor:
        enforce_baseline(floor, rules)
    prior = db.execute(
        "SELECT digest FROM policy_rollouts WHERE project=? AND revision=? LIMIT 1",
        (body["project"], rules["revision"]),
    ).fetchone()
    check(
        not prior or prior[0] == rules["digest"],
        "Revision reused with different rules. Request a higher rollout with a unique revision.",
    )
    return rules


def activate(store, project, path, *, trust=None, checkpoint=None, baseline=None, preview=False):
    """Serialize activation with writes. A verified fork stays blocked until a higher rollout."""
    # A synced file may take time to download. Never wait for it under the writer lock.
    raw = read_package(path)
    initial_floor = policy.select(baseline, None) if baseline else None
    problem = None
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        old = current(store.db, project)
        now = store.clock()
        if old:
            check(not trust and not baseline, "This project already has a pinned key and baseline.")
            trust = old["trust"]
            floor = old["baseline"]
        else:
            check(
                trust and checkpoint,
                "First use needs --trust PUBLIC_KEY and --checkpoint ROLLOUT from the maintainer.",
            )
            floor = initial_floor
        package = verify(raw, trust, project)
        body = package["body"]
        number = body.get("rollout")
        check(type(number) is int and 0 < number < 2**63, "Invalid rollout number.")
        check(checkpoint is None or number == checkpoint, "Rollout does not match the trusted checkpoint.")
        same = False
        if old:
            active = old["package"]["body"]
            check(body.get("team") == active["team"], "Team binding changed.")
            check(
                not old.get("recovered") or checkpoint,
                "Confirm the current rollout with --checkpoint after recovery.",
            )
            check(number >= active["rollout"], "Older rollout ignored.")
            check(
                number > old.get("blocked_rollout", 0), "This rollout is on hold. Request a higher rollout."
            )
            same = number == active["rollout"]
            if same and old["package"] == package and not old.get("recovered"):
                return dict(summary(old, now), result="unchanged")
        try:
            check(
                not same or old["package"] == package,
                "Conflicting signed packages for one rollout. Request a higher rollout.",
            )
            candidate = candidate_rules(store.db, body, floor, now)
        except policy.ConfigError as exc:
            if preview or not old:
                raise
            problem = exc
            replace_state(store, dict(old, hold=str(exc), blocked_rollout=number), now)
        else:
            state = dict(trust=trust, baseline=floor, package=package, hold=None)
            if old and old.get("recovered") and not preview:
                # Also cover restores made by earlier clients with incomplete projections.
                store.rebuild_summaries()
            if same and not preview:
                counts = replace_state(store, state, now)
            else:
                counts = update_features(store, state, now, preview)
                if not preview:
                    projects.register(store.db, project, now, None, store.origin)
                    store.db.execute(
                        "INSERT INTO policy_rollouts VALUES(?,?,?,?,?)",
                        (project, number, candidate["revision"], candidate["digest"], json.dumps(state)),
                    )
    if problem:
        raise problem
    before = old["package"]["body"]["rules"]["review"]["checks"] if old else {}
    after = candidate["review"]["checks"]
    return dict(
        summary(state, now),
        result="preview" if preview else "applied",
        added=sorted(after.keys() - before.keys()),
        removed=sorted(before.keys() - after.keys()),
        changed=sorted(name for name in after.keys() & before.keys() if after[name] != before[name]),
        **counts,
    )
