"""Opt-in issue workflow. The first local binding establishes the authority."""

import hashlib
import json
import re
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import kits, schemes, withdrawals
from .policy import ConfigError, label, load_yaml, sequence
from .tracker import Delivery, Error, require

TOPIC = "dailies.issue-workflow.v1"


def register(parser):
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--bind", metavar="CATALOG", help="Pin a reviewed local scheme")
    actions.add_argument("--migrate", metavar="CATALOG", help="Apply a new revision, including rollback")
    actions.add_argument("--approve", nargs=2, metavar=("TO", "CHECK"), help="Attest one check for a move")
    actions.add_argument("--move", metavar="TO")
    parser.add_argument("--initial", help="Starting ready state for --bind")
    parser.add_argument("--grants", help="YAML containing the authority and public signer grants")
    parser.add_argument("--repo", action="append", default=[])
    parser.add_argument(
        "--map", dest="mapping", nargs=2, action="append", default=[], metavar=("OLD", "NEW")
    )
    parser.add_argument("--reference", help="Evidence identifier for --approve")
    parser.add_argument("--signing-key", help="Private signing file, required for changes")
    parser.add_argument("--expected", type=int, help="Issue event count shown by workflow")


def writing(opts):
    return any(opts[k] is not None for k in ("bind", "migrate", "approve", "move"))


def grants(file):
    with Path(file).open("rb") as stream:
        raw = stream.read(65537)
    require(len(raw) <= 65536, "Keep grants within 64 KiB.")
    try:
        doc = load_yaml(raw.decode())
    except UnicodeDecodeError as exc:
        raise ConfigError("Expected UTF-8 grants.") from exc
    require(
        isinstance(doc, dict)
        and set(doc) == {"authority", "members"}
        and isinstance(doc["members"], dict)
        and doc["authority"] in list(doc["members"]),
        "Name an authority in the member list.",
    )
    for public, rules in doc["members"].items():
        require(
            re.fullmatch("[0-9a-f]{64}", public)
            and isinstance(rules, dict)
            and set(rules) == {"roles", "checks"}
            and all(v == [] or sequence(v) for v in rules.values()),
            "Use public Ed25519 keys and lists of roles and checks.",
        )
    return doc


def canonical(body):
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def history(feature, source):
    """Check the signed chain and collect only receipts for the current issue revision."""
    policy = state = previous = None
    receipts = {}
    revisions = set()
    delivery = Delivery()
    for index, event in enumerate(feature.events):
        if event["kind"] in ("stage", "stages"):
            delivery.apply(event)
        if not event.get("workflow_receipt"):
            receipts.clear()
            continue
        try:
            entry = event["payload"]
            body = entry["body"]
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(body["signer"])).verify(
                bytes.fromhex(entry["signature"]), canonical(body)
            )
        except (KeyError, TypeError, ValueError, InvalidSignature) as exc:
            raise Error("Invalid workflow signature.") from exc
        require(
            body["scope"] == [TOPIC, source, feature.project, feature.key, index, previous],
            "Workflow history does not match this issue.",
        )
        if "policy" in body:
            candidate = body["policy"]
            require(
                body["signer"] == candidate["grants"]["authority"]
                and (not policy or body["signer"] == policy["grants"]["authority"]),
                "Unexpected workflow authority.",
            )
            policy = candidate
            revisions.add(policy["revision"])
        else:
            args = dict(move=body["state"], approve=None)
            if body["action"] == "approve":
                args.update(approve=(body["to"], body["check"]), reference=body["reference"])
            expected = transition(delivery.finished, policy, state, receipts, body["signer"], args)
            require(expected["state"] == body["state"], "Unexpected workflow state.")
        state = body["state"]
        require(
            event["workflow_receipt"] == summary(policy, state) and body["at"] == event["at"],
            "Workflow summary does not match its receipt.",
        )
        previous = hashlib.sha256(canonical(entry)).hexdigest()
        if body["action"] == "approve":
            receipts[body["to"], body["check"]] = body["reference"]
        else:
            receipts.clear()
    return policy, state, previous, receipts, revisions


def binding(feature, prior, state, revisions, public, opts):
    require(bool(opts["bind"]) == (prior is None), "Bind once, then use --migrate.")
    require(not prior or public == prior["grants"]["authority"], "Only the pinned authority can migrate.")
    require(not prior or not opts["repo"], "Repository scope is pinned.")
    repos = prior["repos"] if prior else sorted(set(opts["repo"]))
    catalog = opts["catalog"]
    require(len(catalog["minimum"]) <= 128, "Use at most 128 minimum checks for a bound workflow.")
    policy = schemes.resolve(catalog, feature.project, repos)
    access = opts["grants"] or (prior and prior["grants"])
    require(access and access["authority"] == public, "Sign with the authority named in --grants.")
    policy.update(grants=access, minimum=catalog["minimum"], repos=repos)
    require(len(canonical(policy)) <= 262144, "Keep the resolved policy and grants within 256 KiB.")
    require(policy["revision"] not in revisions, "Choose a fresh revision even for rollback.")
    if prior:
        require(set(prior["minimum"]) <= set(policy["minimum"]), "Retain minimum checks.")
        changes = schemes.compare(prior, policy, opts["mapping"])
        require(not changes["unmapped"], "Map all old states without changing categories.")
        return policy, changes["mapped"][state]
    state = opts["initial"]
    require(policy["states"].get(state, {}).get("category") == "ready", "Choose an initial ready state.")
    return policy, state


def transition(delivered, policy, state, receipts, public, opts):
    require(policy, "Bind a scheme before changing workflow state.")
    target = opts["approve"][0] if opts["approve"] else opts["move"]
    rule = next((m for m in policy["moves"] if m["from"] == state and m["to"] == target), None)
    require(rule, "Transition not defined.")
    member = policy["grants"]["members"].get(public)
    require(member, "Signer is not a member.")
    if opts["approve"]:
        check = opts["approve"][1]
        require(
            check != "delivery-receipt" and check in rule["checks"] and check in member["checks"],
            "Signer cannot attest this check for this move.",
        )
        require(
            label(opts["reference"]) and len(opts["reference"]) <= 200, "Supply a short evidence reference."
        )
        return dict(state=state, to=target, check=check, reference=opts["reference"])
    require(set(member["roles"]).intersection(rule["roles"]), "Signer has no role for this move.")
    missing = [
        c for c in rule["checks"] if not (delivered if c == "delivery-receipt" else (target, c) in receipts)
    ]
    require(not missing, "Missing checks: " + ", ".join(missing))
    return dict(state=target)


def summary(policy, state):
    return dict(
        scheme=policy["scheme"], revision=policy["revision"], state=state, **policy["states"][state]
    )


def change(db, feature, t, actor, *, user, signer, **opts):
    require(feature.key, "Unknown issue.")
    source = withdrawals.source(db)
    policy, state, previous, receipts, revisions = history(feature, source)
    public = signer.public_key().public_bytes_raw().hex()
    action = next(k for k in ("bind", "migrate", "approve", "move") if opts[k] is not None)
    body = dict(
        action=action,
        signer=public,
        scope=[TOPIC, source, feature.project, feature.key, len(feature.events), previous],
        at=t,
    )
    if action in ("bind", "migrate"):
        policy, state = binding(feature, policy, state, revisions, public, opts)
        body.update(policy=policy, state=state)
    else:
        body.update(transition(feature.delivery.finished, policy, state, receipts, public, opts))
    entry = dict(body=body, signature=signer.sign(canonical(body)).hex())
    events = feature.change("record", t, actor, user, topic=TOPIC, payload=entry)
    view = summary(policy, body["state"])
    detail = f"Workflow · {action} · {view['label']}"
    if action == "approve":
        detail += f" · {body['check']} for {body['to']}"
    events[0].update(workflow_receipt=view, detail=detail)
    return events


def command(store, key, actor, opts, as_json):
    require(not opts["mapping"] or opts["migrate"], "Use --map with --migrate.")
    require(
        not (opts["repo"] or opts["initial"]) or opts["bind"],
        "Set repositories and initial state at binding.",
    )
    require(
        not opts["grants"] or opts["bind"] or opts["migrate"], "Use grants only for binding or migration."
    )
    require(bool(opts["approve"]) == bool(opts["reference"]), "Use --approve with --reference.")
    require(
        all(
            opts[k] is None or label(opts[k])
            for k in ("bind", "migrate", "move", "grants", "initial", "reference")
        ),
        "Use nonempty workflow arguments.",
    )
    require(
        len(opts["repo"]) <= 100 and all(label(repo) and len(repo) <= 256 for repo in opts["repo"]),
        "Use up to 100 repository IDs of at most 256 characters.",
    )
    if writing(opts):
        require(
            opts["signing_key"] and opts["expected"] is not None, "Supply --expected and --signing-key."
        )
        opts = dict(opts)
        if opts["bind"] or opts["migrate"]:
            opts["catalog"] = schemes.read(opts["bind"] or opts["migrate"])
        if opts["grants"]:
            opts["grants"] = grants(opts["grants"])
        signer = kits.sealing_key(opts.pop("signing_key"))
        store.write(key, "workflow", actor, expected_events=opts.pop("expected"), signer=signer, **opts)
    else:
        require(opts["signing_key"] is None and opts["expected"] is None, "Choose a workflow change first.")
    feature = store.read(key)
    require(feature.key, "Unknown issue.")
    policy, state, _, receipts, _ = history(feature, withdrawals.source(store.db))
    result = dict(key=key, expected=len(feature.events), state=state, moves=[])
    if policy:
        result.update(
            scheme=policy["scheme"],
            revision=policy["revision"],
            repos=policy["repos"],
            **policy["states"][state],
        )
        for rule in policy["moves"]:
            if rule["from"] == state:
                target = rule["to"]
                evidence = {c: r for (dest, c), r in receipts.items() if dest == target}
                if feature.delivery.finished and "delivery-receipt" in rule["checks"]:
                    evidence["delivery-receipt"] = "Native delivery"
                result["moves"].append(
                    dict(**rule, evidence=evidence, missing=sorted(set(rule["checks"]) - evidence.keys()))
                )
    if as_json:
        print(json.dumps(result))
    else:
        print(f"{key} · {result.get('label', 'No workflow')} · --expected {result['expected']}")
        for m in result["moves"]:
            print(
                f"  → {m['to']} · roles {', '.join(m['roles'])} · missing {', '.join(m['missing']) or 'none'}"
            )
