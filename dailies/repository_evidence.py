"""Provider-reported repository observations. Import and read only local data."""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import policy
from .tracker import Error, require

TOPIC = "dailies.repository.v1"
MAX_FILE = 64 * 1024
MAX_CHECKS = 32
MAX_AGE = 30 * 60
PROVIDERS = ("github", "bitbucket-cloud", "bitbucket-data-center")
REVIEW_STATES = ("approved", "changes_requested", "pending", "unknown")
CHECK_STATES = ("passed", "failed", "pending", "skipped", "stopped")
PR_STATES = ("open", "draft", "merged", "closed", "declined", "superseded")
AVAILABILITY = ("available", "offline", "partial")
IDENTITY = re.compile(r"[A-Za-z0-9.-]+/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
DC_IDENTITY = re.compile(r"[A-Za-z0-9.-]+(?::[1-9][0-9]{0,4})?(?:/[A-Za-z0-9_.~-]+){2,}")
COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
ROOT = {"version", "provider", "repository", "number", "observed_at", "availability"}
DETAIL = {"head", "target", "comparison", "review", "checks", "pr_state"}


def is_commit(value):
    return isinstance(value, str) and COMMIT.fullmatch(value)


def is_repository(value, *, data_center=False):
    pattern = DC_IDENTITY if data_center else IDENTITY
    if not isinstance(value, str) or len(value) > 240 or not pattern.fullmatch(value):
        return False
    authority, *segments = value.split("/")
    if any(part in (".", "..") for part in [authority, *segments]):
        return False
    _, separator, port = authority.partition(":")
    return not separator or int(port) <= 65535


def reference(snapshot):
    return snapshot["provider"], snapshot["repository"], snapshot["number"]


def observation_time(value):
    try:
        if isinstance(value, str):
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        require(
            isinstance(value, datetime) and value.utcoffset() is not None,
            "Include a timezone in observed_at.",
        )
        return value.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise Error("Expected an ISO 8601 observed_at with a timezone.") from exc


def validate(document, recorded_at):
    """Validate evidence without interpreting a provider result as a decision."""
    require(
        isinstance(document, dict) and ROOT <= document.keys(), "Missing repository observation fields."
    )
    availability = document["availability"]
    require(availability in AVAILABILITY, "Unknown availability.")
    if availability == "available":
        require(
            {"head", "target"} <= document.keys() and document.keys() <= ROOT | DETAIL,
            "Available observations need head and target and may include comparison, review and checks.",
        )
    else:
        require(
            document.keys() == ROOT, "An unavailable report must contain only identity and observed_at."
        )
    require(
        type(document["version"]) is int and document["version"] == 1,
        "Expected repository evidence version 1.",
    )
    require(document["provider"] in PROVIDERS, "Unsupported repository provider.")
    data_center = document["provider"] == "bitbucket-data-center"
    require(
        is_repository(document["repository"], data_center=data_center),
        "Expected a repository identity with a host, project or owner, and repository.",
    )
    require(
        type(document["number"]) is int and 0 < document["number"] < 2**31,
        "Expected a positive pull request number.",
    )
    observed = observation_time(document["observed_at"])
    require(
        observed <= datetime.fromtimestamp(recorded_at, timezone.utc),
        "Repository observation time is in the future.",
    )
    result = dict(document, observed_at=observed.isoformat())
    if availability != "available":
        return result

    for name in ("head", "target"):
        branch = document[name]
        require(
            isinstance(branch, dict)
            and branch.keys() == {"repository", "branch", "commit"}
            and is_repository(branch["repository"], data_center=data_center)
            and policy.label(branch["branch"])
            and len(branch["branch"]) <= 240
            and is_commit(branch["commit"]),
            f"Expected {name} repository, branch and full lowercase commit hash.",
        )
    require(
        document["target"]["repository"] == document["repository"],
        "The target must be in the pull request repository.",
    )
    if "pr_state" in document:
        require(document["pr_state"] in PR_STATES, "Unsupported reported pull request state.")
    if "comparison" in document:
        comparison = document["comparison"]
        require(
            isinstance(comparison, dict)
            and comparison.keys() == {"head", "target", "ahead", "behind"}
            and is_commit(comparison["head"])
            and is_commit(comparison["target"])
            and all(
                type(comparison[key]) is int and 0 <= comparison[key] < 2**31 for key in ("ahead", "behind")
            ),
            "Comparison requires two commit hashes and nonnegative ahead and behind counts.",
        )
    if "review" in document:
        review = document["review"]
        require(
            isinstance(review, dict)
            and review.keys() == {"head", "state"}
            and is_commit(review["head"])
            and review["state"] in REVIEW_STATES,
            "Review requires a commit hash and a supported state.",
        )
    checks = document.get("checks", [])
    require(isinstance(checks, list) and len(checks) <= MAX_CHECKS, "Expected up to 32 checks.")
    names = set()
    for check in checks:
        require(
            isinstance(check, dict)
            and check.keys() == {"name", "state", "head"}
            and policy.label(check["name"])
            and len(check["name"]) <= 160
            and is_commit(check["head"])
            and check["state"] in CHECK_STATES
            and check["name"] not in names,
            "Expected unique check names, full commit hashes and supported states.",
        )
        names.add(check["name"])
    return result


def import_file(store, key, actor, user, path):
    try:
        with Path(path).expanduser().open("rb") as stream:
            raw = stream.read(MAX_FILE + 1)
        require(len(raw) <= MAX_FILE, "Repository observation exceeds 64 KiB.")
        source = policy.load_yaml(raw.decode("utf-8"))
    except (OSError, UnicodeError, policy.ConfigError) as exc:
        raise Error("Cannot read the repository observation as YAML or JSON.") from exc
    record = validate(source, store.clock())
    store.write(key, "record", actor, user=user, topic=TOPIC, payload=record)


def evidence(feature, now, limit=None):
    """Display the latest observation and retain last seen values through missing data."""
    current = {}
    last_seen = {}
    for event in feature.events:
        if event["kind"] != "record" or event["topic"] != TOPIC:
            continue
        try:
            snapshot = validate(event["payload"], event["at"])
        except Error:
            continue
        identity = reference(snapshot)
        when = observation_time(snapshot["observed_at"]).timestamp()
        previous = current.get(identity)
        if previous is None or when > previous[0]:
            current[identity] = (when, snapshot, False)
        elif when == previous[0] and snapshot != previous[1]:
            current[identity] = (when, previous[1], True)
        if snapshot["availability"] == "available":
            prior = last_seen.get(identity)
            if prior is None or when > prior[0]:
                last_seen[identity] = (when, snapshot)
            elif when == prior[0] and snapshot != prior[1]:
                last_seen[identity] = (when, None)

    ordered = sorted(current.values(), key=lambda item: (-item[0], reference(item[1])))
    output = []
    for when, report, conflict in ordered[:limit]:
        snapshot = last_seen.get(reference(report), (0, None))[1]
        state = report["availability"]
        state = (
            "conflict" if conflict else "stale" if state == "available" and now - when > MAX_AGE else state
        )
        view = {
            "provider": report["provider"],
            "repository": report["repository"],
            "number": report["number"],
            "observed_at": report["observed_at"],
            "state": state,
            "last_seen": None,
        }
        if snapshot:
            head, target = snapshot["head"]["commit"], snapshot["target"]["commit"]
            comparison = snapshot.get("comparison")
            review = snapshot.get("review")
            view["last_seen"] = {
                "observed_at": snapshot["observed_at"],
                "head": snapshot["head"],
                "target": snapshot["target"],
                "pr_state": snapshot.get("pr_state"),
                "comparison": comparison,
                "comparison_matches": bool(
                    comparison and comparison["head"] == head and comparison["target"] == target
                ),
                "review": review,
                "review_matches": bool(review and review["head"] == head),
                "checks": [
                    dict(check, matches=check["head"] == head) for check in snapshot.get("checks", [])
                ],
            }
        output.append(view)
    return {"observations": output, "count": len(ordered)}


def command(
    store, key, actor, user, path, as_json, *, github=None, bitbucket_dc=None, bitbucket_cloud=None
):
    feature = store.read(key)
    require(feature.key, f"Unknown feature {key}. Run dailies list.")
    if path:
        import_file(store, key, actor, user, path)
    if github:
        from .github_evidence import refresh

        record = refresh(github, store.clock())
        store.write(key, "record", actor, user=user, topic=TOPIC, payload=record)
    if bitbucket_dc:
        from .bitbucket_dc_evidence import refresh

        record = refresh(bitbucket_dc, store.clock())
        store.write(key, "record", actor, user=user, topic=TOPIC, payload=record)
    if bitbucket_cloud:
        from .bitbucket_cloud_evidence import refresh

        record = refresh(bitbucket_cloud, store.clock())
        store.write(key, "record", actor, user=user, topic=TOPIC, payload=record)
    if path or github or bitbucket_dc or bitbucket_cloud:
        feature = store.read(key)
    result = evidence(feature, store.clock())
    if as_json:
        print(json.dumps(result))
        return 0
    if not result["observations"]:
        print("No repository observations. Import a snapshot with dailies repo FEATURE --from FILE.")
    for entry in result["observations"]:
        print(f"{entry['repository']} #{entry['number']} · {entry['state']} · {entry['observed_at']}")
        receipt = entry["last_seen"]
        if receipt and receipt["comparison_matches"]:
            comparison = receipt["comparison"]
            print(
                f"  Last seen at {receipt['observed_at']} · {comparison['ahead']} ahead · {comparison['behind']} behind"
            )
    return 0
