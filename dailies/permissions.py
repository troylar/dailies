"""Offline what-if exercise. No identities are verified and nothing is activated."""

import json
from pathlib import Path

from .policy import ConfigError, check, label, load_yaml, sequence


def register(sub):
    p = sub.add_parser("permissions", help="Simulate team approval rules without granting access")
    p.add_argument("file")
    p.add_argument("project")
    p.add_argument("change", help="team-defined change type")
    p.add_argument("--proposer", required=True)
    p.add_argument("--reviewer", action="append", default=[])
    p.add_argument("--json", action="store_true")


def groups(scope):
    check(isinstance(scope, dict) and set(scope) == {"roles", "rules"}, "Specify roles and rules.")
    roles = scope["roles"]
    check(
        isinstance(roles, dict) and roles and all(label(k) and sequence(v) for k, v in roles.items()),
        "Expected named roles with distinct member IDs.",
    )
    rules = scope["rules"]
    check(isinstance(rules, dict) and rules, "Define at least one rule.")
    for change, rule in rules.items():
        check(
            label(change) and isinstance(rule, dict) and set(rule) == {"propose", "review", "minimum"},
            "Specify propose, review and minimum for each change.",
        )
        for key in ("propose", "review"):
            check(sequence(rule[key]) and set(rule[key]) <= roles.keys(), "Unknown or repeated role.")
        check(
            type(rule["minimum"]) is int and rule["minimum"] >= 1,
            "Require at least one independent reviewer.",
        )
    return roles, rules


def simulate(doc, project, change, proposer, reviewer):
    check(
        isinstance(doc, dict)
        and set(doc) == {"version", "baseline", "projects"}
        and type(doc["version"]) is int
        and doc["version"] == 1,
        "Expected permissions format 1.",
    )
    projects = doc["projects"]
    check(
        isinstance(projects, dict) and all(map(label, projects)) and project in projects,
        "Choose a configured project.",
    )
    base = groups(doc["baseline"])
    local = {name: groups(scope) for name, scope in projects.items()}[project]
    checks = []
    for name, (roles, rules) in (("baseline", base), ("project", local)):
        check(change in rules, "Change must be defined at both levels.")
        rule = rules[change]

        def members(key, rule=rule, roles=roles):
            return {member for role in rule[key] for member in roles[role]}

        allowed = proposer in members("propose")
        eligible = members("review") - {proposer}
        count = len(set(reviewer) & eligible)
        checks.append(
            dict(
                scope=name,
                proposer_eligible=allowed,
                independent_reviews=count,
                minimum=rule["minimum"],
                shortfall=max(0, rule["minimum"] - count),
                possible=len(eligible) >= rule["minimum"],
            )
        )
    return dict(
        simulation=True,
        authorized=False,
        requirements_met=all(c["proposer_eligible"] and not c["shortfall"] for c in checks),
        checks=checks,
    )


def show(file, as_json, **opts):
    with Path(file).open("rb") as stream:
        data = stream.read(65537)
    check(len(data) <= 65536, "Keep permission examples within 64 KiB.")
    try:
        doc = load_yaml(data.decode())
    except UnicodeDecodeError as exc:
        raise ConfigError("Use a UTF-8 permission file.") from exc
    report = simulate(doc, **opts)
    if as_json:
        print(json.dumps(report))
    else:
        print("Simulation only · unverified names · no access granted")
        for row in report["checks"]:
            print(
                row["scope"],
                "· proposer",
                "eligible" if row["proposer_eligible"] else "ineligible",
                "· independent reviews",
                str(row["independent_reviews"]) + "/" + str(row["minimum"]),
                "" if row["possible"] else "· insufficient eligible reviewers",
            )
    return 0 if report["requirements_met"] else 1
