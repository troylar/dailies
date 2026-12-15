"""Read-only rehearsal of versioned status schemes, independent of board layouts."""

import hashlib
import json
from pathlib import Path

from .policy import ConfigError, check, label, load_yaml, sequence


def register(sub):
    p = sub.add_parser("scheme", help="Preview workflow bindings, gates and state migrations offline")
    p.add_argument("file")
    p.add_argument("project")
    p.add_argument("--repo", action="append", default=[], help="repository ID, repeat for shared work")
    p.add_argument("--move", nargs=2, metavar=("FROM", "TO"))
    p.add_argument("--role", help="hypothetical role for the move")
    p.add_argument("--evidence", action="append", default=[], help="hypothetical check ID")
    p.add_argument("--previous", help="previous catalog to compare at the same scope")
    p.add_argument("--map", dest="mapping", nargs=2, action="append", default=[], metavar=("OLD", "NEW"))
    p.add_argument("--json", action="store_true")


def read(path: str) -> dict:
    with Path(path).open("rb") as stream:
        data = stream.read(65537)
    check(len(data) <= 65536, "Keep scheme catalogs within 64 KiB.")
    try:
        doc = load_yaml(data.decode("utf-8"))
    except (UnicodeDecodeError, ConfigError) as exc:
        raise ConfigError("Use a valid UTF-8 scheme catalog without duplicate keys or aliases.") from exc
    check(
        isinstance(doc, dict)
        and set(doc) == {"version", "revision", "minimum", "schemes", "default", "bindings"},
        "Specify version, revision, minimum, schemes, default and bindings.",
    )
    check(
        type(doc["version"]) is int and doc["version"] == 1 and label(doc["revision"]),
        "Use version 1 and a named revision.",
    )
    check(sequence(doc["minimum"]), "Specify distinct minimum checks.")
    schemes = doc["schemes"]
    check(
        isinstance(schemes, dict) and label(doc["default"]) and doc["default"] in schemes,
        "Unknown default scheme.",
    )
    for name, scheme in schemes.items():
        check(
            label(name) and isinstance(scheme, dict) and set(scheme) == {"states", "moves"},
            "Expected named schemes with states and moves.",
        )
        states = scheme["states"]
        check(isinstance(states, dict) and states, "Define at least one state.")
        for key, state in states.items():
            check(
                label(key)
                and isinstance(state, dict)
                and set(state) == {"label", "category"}
                and label(state["label"])
                and state["category"] in ("ready", "in-progress", "done"),
                "Use stable state IDs, labels and reporting categories.",
            )
        seen = set()
        check(isinstance(scheme["moves"], list), "Expected a list of moves.")
        for move in scheme["moves"]:
            check(
                isinstance(move, dict)
                and set(move) == {"from", "to", "roles", "checks"}
                and sequence(move["roles"])
                and (move["checks"] == [] or sequence(move["checks"])),
                "Specify move endpoints, roles and checks.",
            )
            pair = (move["from"], move["to"])
            check(
                all(label(s) and s in states for s in pair) and pair[0] != pair[1] and pair not in seen,
                "Unknown, repeated or self transition.",
            )
            seen.add(pair)
    check(isinstance(doc["bindings"], list), "Expected a list of bindings.")
    for binding in doc["bindings"]:
        check(
            isinstance(binding, dict)
            and set(binding) in ({"project", "scheme"}, {"project", "repo", "scheme"})
            and all(map(label, binding.values()))
            and binding["scheme"] in schemes,
            "Invalid project or repository binding.",
        )
    doc["digest"] = hashlib.sha256(data).hexdigest()
    return doc


def resolve(doc: dict, project: str, repos: list[str]) -> dict:
    check(label(project) and all(map(label, repos)), "Use a project and valid repository IDs.")
    bindings = [b for b in doc["bindings"] if b["project"] == project]
    defaults = {b["scheme"] for b in bindings if "repo" not in b} or {doc["default"]}
    check(len(defaults) == 1, "Conflicting project schemes.")
    choices = set()
    for repo in repos:
        choices.update({b["scheme"] for b in bindings if b.get("repo") == repo} or defaults)
    choices = choices or defaults
    check(len(choices) == 1, "Conflicting repository schemes. Preview each repository separately.")
    name = choices.pop()
    scheme = doc["schemes"][name]
    moves = []
    for move in scheme["moves"]:
        required = set(doc["minimum"]).union(move["checks"])
        if scheme["states"][move["to"]]["category"] == "done":
            required.add("delivery-receipt")
        moves.append({**move, "checks": sorted(required)})
    return dict(
        revision=doc["revision"], digest=doc["digest"], scheme=name, states=scheme["states"], moves=moves
    )


def compare(old: dict, new: dict, mapping: list) -> dict:
    check(
        old["revision"] != new["revision"] or old["digest"] == new["digest"],
        "Changed catalog needs a new revision, including rollback.",
    )
    aliases = dict(mapping)
    check(
        len(aliases) == len(mapping)
        and aliases.keys() <= old["states"].keys()
        and all(v in new["states"] for v in aliases.values()),
        "Use each known old state once and map to a known destination.",
    )
    missing = []
    mapped = {}
    for key, state in old["states"].items():
        target = aliases.get(key, key)
        if target not in new["states"] or state["category"] != new["states"][target]["category"]:
            missing.append(key)
        else:
            mapped[key] = target
    check(len(set(mapped.values())) == len(mapped), "Each old state needs a distinct destination.")
    before = {(mapped.get(m["from"]), mapped.get(m["to"])): m for m in old["moves"]}
    after = {(m["from"], m["to"]): m for m in new["moves"]}
    return dict(
        previous=old["revision"],
        previous_digest=old["digest"],
        mapped=mapped,
        unmapped=missing,
        changed_moves=[m for m in new["moves"] if before.get((m["from"], m["to"])) != m],
        removed_moves=[
            m for m in old["moves"] if (mapped.get(m["from"]), mapped.get(m["to"])) not in after
        ],
    )


def show(file, project, repo, move, role, evidence, previous, mapping, as_json):
    check(
        bool(move) == bool(role) and (move or not evidence),
        "Use --move FROM TO with --role to test evidence.",
    )
    check(previous or not mapping, "Use --previous with state mappings.")
    catalog = read(file)
    result = resolve(catalog, project, repo)
    result.update(simulation=True, authorized=False, project=project, repos=repo)
    problems = []
    if previous:
        prior = read(previous)
        check(
            set(prior["minimum"]) <= set(catalog["minimum"]),
            "Retain all minimum checks when migrating or rolling back.",
        )
        changes = compare(resolve(prior, project, repo), result, mapping)
        result["migration"] = changes
        problems.extend("Unmapped or recategorized state: " + k for k in changes["unmapped"])
    if move:
        rule = next((m for m in result["moves"] if [m["from"], m["to"]] == move), None)
        if not rule:
            problems.append("Transition not defined.")
        else:
            if role not in rule["roles"]:
                problems.append("Role not permitted.")
            problems.extend("Missing check: " + c for c in rule["checks"] if c not in evidence)
    result.update(move=move, role=role, evidence=evidence, problems=problems, requirements_met=not problems)
    if as_json:
        print(json.dumps(result))
    else:
        print(f"Preview only · {result['scheme']} · {result['revision']} · no changes applied")
        for key, state in result["states"].items():
            print(f"  {key} · {state['label']} · {state['category']}")
        for m in result["moves"]:
            print(f"  {m['from']} → {m['to']} · {', '.join(m['roles'])} · {', '.join(m['checks'])}")
        if previous:
            print(
                f"Compared with {changes['previous']} · {len(changes['changed_moves'])} new or changed moves · {len(changes['removed_moves'])} removed"
            )
        print("\n".join(problems) or "Preview checks passed.")
    return int(bool(problems))
