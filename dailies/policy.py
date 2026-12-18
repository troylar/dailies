"""Validate shared, declarative project rules and evaluate reported review evidence."""

import hashlib
import json
import time
from pathlib import Path


class ConfigError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise ConfigError(message)


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        check(key not in obj, "Duplicate configuration key.")
        obj[key] = value
    return obj


def label(value):
    return isinstance(value, str) and bool(value) and value.strip() == value and value.isprintable()


def sequence(names):
    return isinstance(names, list) and names and all(map(label, names)) and len(set(names)) == len(names)


def validate(profile):
    check(
        isinstance(profile, dict)
        and not profile.keys() - {"revision", "stages", "workflows", "review", "preflight", "attachments"},
        "Unknown team setting.",
    )
    check(label(profile.get("revision")), "Set a team revision string.")
    check(sequence(profile.get("stages")), "Expected distinct delivery stages.")
    flows = profile.get("workflows", {})
    check(
        isinstance(flows, dict) and all(label(k) and sequence(v) for k, v in flows.items()),
        "Invalid workflow.",
    )
    if "attachments" in profile:
        from . import file_limits

        file_limits.validate(profile["attachments"])
    if "preflight" in profile:
        from .preflight import validate_rules

        validate_rules(profile["preflight"])
    if "review" not in profile:
        return
    review = profile["review"]
    check(
        isinstance(review, dict)
        and {"stage", "checks"} <= review.keys()
        and not review.keys() - {"stage", "checks", "block_changes"},
        "Expected review.stage, review.checks and optional review.block_changes.",
    )
    check(
        isinstance(review.get("block_changes", True), bool), "review.block_changes must be true or false."
    )
    check(review["stage"] in profile["stages"], "Review must refer to a delivery stage.")
    checks = review["checks"]
    check(isinstance(checks, dict) and checks, "Review needs at least one check.")
    for key, rule in checks.items():
        check(
            label(key) and isinstance(rule, dict) and set(rule) == {"source", "weight"},
            "Invalid review check.",
        )
        check(rule["source"] in ("human", "ci"), "Checks require human or ci evidence.")
        check(
            type(rule["weight"]) is int and 1 <= rule["weight"] <= 1000,
            "Use integer weights between 1 and 1000.",
        )


def load_yaml(text):
    try:
        import yaml
    except ImportError as exc:
        raise ConfigError(
            "Install PyYAML 6 or install Dailies from pyproject.toml for YAML support."
        ) from exc

    class Loader(yaml.SafeLoader):
        def compose_node(self, parent, index):
            if self.check_event(yaml.AliasEvent):
                raise ConfigError("Use explicit configuration values instead of YAML aliases.")
            return super().compose_node(parent, index)

        def construct_mapping(self, node, deep=False):
            pairs = self.construct_pairs(node, deep=deep)
            check(all(isinstance(k, str) for k, _ in pairs), "Use string keys in the team configuration.")
            return unique_object(pairs)

    try:
        return yaml.load(text, Loader=Loader)
    except (yaml.YAMLError, RecursionError, ValueError) as exc:
        raise ConfigError("Invalid YAML configuration: " + str(exc)) from exc
    except (KeyError, IndexError, AttributeError):
        raise ConfigError("Invalid YAML configuration: malformed typed value.") from None


def profiles(path):
    check(path, "Select a configuration file using --config or DAILIES_CONFIG.")
    try:
        file = Path(path).expanduser()
        text = file.read_text(encoding="utf-8")
        doc = (
            json.loads(text, object_pairs_hook=unique_object)
            if file.suffix.lower() == ".json"
            else load_yaml(text)
        )
    except (json.JSONDecodeError, RecursionError, UnicodeError) as exc:
        raise ConfigError("Invalid JSON configuration.") from exc
    check(
        isinstance(doc, dict)
        and set(doc) == {"version", "teams"}
        and type(doc["version"]) is int
        and doc["version"] == 1,
        "Expected version 1 and teams.",
    )
    check(isinstance(doc["teams"], dict) and doc["teams"], "No teams configured.")
    result = {}
    for team, profile in doc["teams"].items():
        check(label(team), "Invalid team name.")
        validate(profile)
        canonical = json.dumps(profile, sort_keys=True, separators=(",", ":")).encode()
        result[team] = dict(profile, team=team, digest=hashlib.sha256(canonical).hexdigest())
    return result


def select(path, team):
    available = profiles(path)
    if team is None and len(available) == 1:
        return next(iter(available.values()))
    check(team in available, "Choose --team from " + ", ".join(available))
    return available[team]


def fresh(gate, now):
    if gate and "expires" in gate and now >= gate["expires"]:
        return dict(
            gate, passed=False, hold=gate["hold"] or "Policy expired. Apply a current signed rollout."
        )
    return gate


def evaluate(profile, prs, now=None):
    """A score measures weighted checks passed. It never overrides a missing or failed check."""
    policy = profile.get("review")
    if not policy:
        return None
    checks = policy["checks"]
    results = []
    for pr in prs:
        if pr["status"] == "closed":
            continue
        blocked = (pr["status"] == "changes" or "changes_since" in pr) and policy.get("block_changes", True)
        rows = []
        for key, rule in checks.items():
            evidence = pr.get("checks", {}).get(key, {})
            if evidence and (
                not pr.get("head")
                or evidence.get("head") != pr.get("head")
                or evidence.get("source") != rule["source"]
                or (
                    "managed" in profile
                    and (
                        evidence.get("digest") != profile["digest"]
                        or evidence.get("rollout") != profile["managed"]["rollout"]
                    )
                )
            ):
                evidence = {}
            rows.append(
                {**rule, "check": key, "status": evidence.get("outcome", "pending"), "evidence": evidence}
            )
        passed = sum(row["weight"] for row in rows if row["status"] == "pass")
        total = sum(row["weight"] for row in rows)
        results.append(
            {
                "ref": pr["ref"],
                "head": pr.get("head"),
                "score": 100 * passed // total,
                "blocked_by_changes": blocked,
                "passed": passed == total and bool(pr.get("head")) and not blocked,
                "checks": rows,
                "advice": pr.get("advice", {}),
            }
        )
    result = {
        "team": profile["team"],
        "revision": profile["revision"],
        "digest": profile["digest"],
        "stage": policy["stage"],
        "block_changes": policy.get("block_changes", True),
        "passed": bool(results) and all(row["passed"] for row in results),
        "prs": results,
    }
    if "managed" in profile:
        result.update(profile["managed"], assurance="local")
        if result["hold"]:
            result["passed"] = False
    return fresh(result, time.time() if now is None else now)
