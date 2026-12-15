"""Evaluate reported checks before a pull request exists."""

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import policy, repository_evidence
from .repository_evidence import is_commit, is_repository, observation_time
from .tracker import Error, pr_key, require

TOPIC = "dailies.preflight.v1"
METRICS = {"changed_lines", "repository_lines", "repository_branches", "unit_tests"}
MODES = {"required", "advisory", "disabled"}
RULE_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
REPORT_LIMIT = 64 * 1024
OBSERVATIONS_LIMIT = 12
FIELDS = {"version", "repository", "branch", "head", "target_ref", "target", "observed_at", "policy"}


def rule_type(name):
    return name if name in METRICS else "check"


def validate_rules(rules):
    policy.check(isinstance(rules, dict) and 0 < len(rules) <= 32, "Define 1–32 Preflight rules.")
    for name, rule in rules.items():
        policy.check(RULE_NAME.fullmatch(name) and isinstance(rule, dict), "Invalid Preflight rule.")
        kind = rule_type(name)
        fields = {"mode"}
        if kind != "check" and kind != "unit_tests":
            fields |= {"minimum"}
        if kind in ("repository_lines", "repository_branches"):
            fields |= {"no_regression"}
        policy.check("mode" in rule and rule.keys() <= fields, f"Invalid Preflight settings for {name}.")
        policy.check(
            rule["mode"] in MODES if isinstance(rule["mode"], str) else False, "Invalid Preflight mode."
        )
        if "minimum" in rule:
            value = rule["minimum"]
            policy.check(
                type(value) is int and 0 <= value <= 100, "Use an integer coverage minimum (0–100)."
            )
        if "no_regression" in rule:
            policy.check(type(rule["no_regression"]) is bool, "no_regression must be true or false.")
        if kind != "check" and kind != "unit_tests":
            policy.check(
                "minimum" in rule or rule.get("no_regression"),
                "Set a coverage minimum or disallow regression.",
            )


def enforce_baseline(base, proposed):
    for name, rule in base.items():
        if rule["mode"] != "required":
            continue
        candidate = proposed.get(name, {})
        policy.check(
            candidate.get("mode") == "required"
            and candidate.get("minimum", 0) >= rule.get("minimum", 0)
            and (not rule.get("no_regression") or candidate.get("no_regression")),
            f"Required Preflight rule weakened or missing: {name}",
        )


def identifier(value):
    return policy.label(value) and len(value) <= 256


def count(value):
    return type(value) is int and 0 <= value <= 10**9


def tally(value):
    require(
        isinstance(value, list) and len(value) == 2 and all(map(count, value)) and value[0] <= value[1],
        "Expected [covered, total] counts.",
    )


def validate_receipt(report, now):
    require(
        isinstance(report, dict)
        and FIELDS <= report.keys()
        and report.keys() <= FIELDS | {"coverage", "tests", "checks", "uncovered", "pr"},
        "Invalid Preflight receipt fields.",
    )
    require(type(report["version"]) is int and report["version"] == 1, "Expected Preflight version 1.")
    require(is_repository(report["repository"], data_center=True), "Expected host/project/repository.")
    require(
        identifier(report["branch"])
        and identifier(report["target_ref"])
        and report["target_ref"].startswith(("refs/heads/", "refs/remotes/")),
        "Specify the branch and a full local or remote-tracking target ref.",
    )
    require(is_commit(report["head"]) and is_commit(report["target"]), "Supply full Git revisions.")
    if "pr" in report:
        repository = report["repository"]
        prefix = (
            repository.removeprefix("github.com/").lower()
            if repository.startswith("github.com/")
            else repository
        )
        require(
            isinstance(report["pr"], str)
            and re.fullmatch(re.escape(prefix) + r"#[1-9][0-9]{0,9}", report["pr"])
            and int(report["pr"].rsplit("#", 1)[1]) < 2**31,
            "Match the receipt repository and PR number. Use owner/repo#N for github.com or host/path/project/repo#N otherwise.",
        )
    stamp = report["policy"]
    require(
        isinstance(stamp, dict)
        and stamp.keys() == {"digest", "rollout"}
        and isinstance(stamp["digest"], str)
        and re.fullmatch(r"[a-f0-9]{64}", stamp["digest"])
        and (stamp["rollout"] is None or type(stamp["rollout"]) is int and stamp["rollout"] > 0),
        "Supply the policy digest and rollout returned by Preflight.",
    )
    observed = observation_time(report["observed_at"])
    require(observed <= datetime.fromtimestamp(now, timezone.utc), "Evidence time is in the future.")
    coverage = report.get("coverage", {})
    require(
        isinstance(coverage, dict) and coverage.keys() <= METRICS - {"unit_tests"},
        "Unknown coverage metric.",
    )
    for name, measurement in coverage.items():
        require(
            isinstance(measurement, dict)
            and {"head", "scope"} <= measurement.keys()
            and measurement.keys() <= {"head", "scope", "target"},
            "Invalid coverage measurement.",
        )
        require(identifier(measurement["scope"]), "Name the coverage suite and instrumentation scope.")
        tally(measurement["head"])
        if "target" in measurement:
            require(name != "changed_lines", "Only repository coverage takes a target baseline.")
            tally(measurement["target"])
    if "tests" in report:
        tests = report["tests"]
        require(
            isinstance(tests, dict)
            and tests.keys() == {"passed", "failed", "skipped", "duration_ms"}
            and all(map(count, tests.values())),
            "Invalid test counts or duration.",
        )
    checks = report.get("checks", {})
    require(
        isinstance(checks, dict)
        and len(checks) <= 32
        and all(
            RULE_NAME.fullmatch(name) and isinstance(result, str) and result in ("pass", "fail")
            for name, result in checks.items()
        ),
        "Invalid named check results.",
    )
    uncovered = report.get("uncovered", [])
    require(
        isinstance(uncovered, list)
        and len(uncovered) <= 50
        and all(
            isinstance(item, list)
            and len(item) == 2
            and identifier(item[0])
            and count(item[1])
            and item[1] > 0
            for item in uncovered
        ),
        "Supply up to 50 uncovered [path, line] pairs.",
    )
    if uncovered:
        covered, total = coverage.get("changed_lines", {}).get("head", (0, 0))
        require(
            len({tuple(item) for item in uncovered}) == len(uncovered) <= total - covered,
            "Uncovered lines exceed the reported gap or contain duplicates.",
        )
    return dict(report, observed_at=observed.isoformat())


def read_receipt(path, now):
    try:
        with Path(path).expanduser().open("rb") as stream:
            raw = stream.read(REPORT_LIMIT + 1)
        require(len(raw) <= REPORT_LIMIT, "Preflight receipt exceeds 64 KiB.")
        report = policy.load_yaml(raw.decode("utf-8"))
    except (OSError, UnicodeError, policy.ConfigError) as exc:
        raise Error("Cannot read the Preflight receipt as YAML or JSON.") from exc
    return validate_receipt(report, now)


def policy_stamp(profile):
    return dict(digest=profile.get("digest"), rollout=profile.get("managed", {}).get("rollout"))


def assess(name, rule, report):
    if name == "unit_tests":
        tests = report.get("tests")
        if not tests or not tests["passed"] + tests["failed"]:
            return "missing"
        return "fail" if tests["failed"] else "pass"
    if name not in METRICS:
        return report.get("checks", {}).get(name, "missing")
    measurement = report.get("coverage", {}).get(name)
    if measurement is None:
        return "missing"
    covered, total = measurement["head"]
    if not total:
        return "not_applicable" if name == "changed_lines" else "missing"
    if covered * 100 < rule.get("minimum", 0) * total:
        return "fail"
    if rule.get("no_regression"):
        baseline, baseline_total = measurement.get("target", (0, 0))
        if not baseline_total:
            return "missing"
        if covered * baseline_total < baseline * total:
            return "fail"
    return "pass"


def evaluate(profile, report, now):
    rules = profile.get("preflight", {})
    managed = profile.get("managed", {})
    hold = managed.get("hold")
    if managed and now >= managed["expires"]:
        hold = "Team policy expired."
    current = report is not None and report["policy"] == policy_stamp(profile)
    checks = []
    for name, rule in rules.items():
        state = rule["mode"]
        if state != "disabled":
            state = assess(name, rule, report) if current else "stale" if report else "missing"
        checks.append(dict(rule, name=name, state=state))
    blocking = sum(
        row["mode"] == "required" and row["state"] not in ("pass", "not_applicable") for row in checks
    )
    return dict(
        checks=checks,
        blocking=blocking,
        ready=bool(rules and current and not blocking and not hold),
        hold=hold,
        report=report,
    )


def identity(report):
    return report["repository"], report["branch"], report["target_ref"], report.get("pr")


def check_binding(report, feature, observations):
    """Compare a reported revision with its named PR, without inferring a PR from a branch."""
    ref = report.get("pr")
    if not ref:
        return None
    pr = feature.prs.get(ref)
    if not pr or not pr.get("head"):
        return "Missing recorded PR head."
    if pr["head"] != report["head"]:
        return "Recorded PR head changed."
    if pr["status"] in ("merged", "closed"):
        return "The pull request is no longer open."
    repository = report["repository"]
    if repository.startswith("github.com/"):
        repository = repository.lower()
    observed = observations.get((repository, int(ref.rsplit("#", 1)[1])))
    if observed:
        if observed["state"] != "available":
            return "Refresh the repository observation."
        snapshot = observed["last_seen"]
        if snapshot["pr_state"] not in (None, "open", "draft"):
            return "Repository reports the pull request is no longer open."
        target = report["target_ref"].removeprefix("refs/heads/")
        if target.startswith("refs/remotes/"):
            target = target.removeprefix("refs/remotes/").partition("/")[2]
        if (
            snapshot["head"]["commit"] != report["head"]
            or snapshot["target"]["commit"] != report["target"]
            or snapshot["head"]["branch"] != report["branch"]
            or snapshot["target"]["branch"] != target
        ):
            return "Repository head or target differs from the receipt."
    return None


def assessment(feature, report, now, conflicts, observations):
    item = evaluate(feature.profile, report, now)
    problem = check_binding(report, feature, observations)
    if identity(report) in conflicts:
        problem = "Conflicting reports at the same time."
    if problem:
        item.update(ready=False, hold=" ".join(filter(None, (item["hold"], problem))))
        for check in item["checks"]:
            if check["mode"] != "disabled":
                check["state"] = "stale"
        item["blocking"] = sum(check["mode"] == "required" for check in item["checks"])
    return dict(item, results="reported", checkout="unchecked")


def evidence(feature, now, limit=None):
    latest = {}
    conflicts = set()
    for event in reversed(feature.events):
        if event["kind"] != "record" or event["topic"] != TOPIC:
            continue
        try:
            report = validate_receipt(event["payload"], event["at"])
        except Error:
            continue
        key = identity(report)
        if key not in latest or report["observed_at"] > latest[key]["observed_at"]:
            latest[key] = report
            conflicts.discard(key)
        elif report["observed_at"] == latest[key]["observed_at"] and report != latest[key]:
            conflicts.add(key)
    observations = {}
    if any(r.get("pr") for r in latest.values()):
        for row in repository_evidence.evidence(feature, now)["observations"]:
            repository = row["repository"]
            if repository.startswith("github.com/"):
                repository = repository.lower()
            key = repository, row["number"]
            observations[key] = {"state": "conflict"} if key in observations else row
    reports = sorted(latest.values(), key=lambda report: report["observed_at"], reverse=True)
    return dict(
        team=feature.profile.get("team"),
        revision=feature.profile.get("revision"),
        policy=policy_stamp(feature.profile),
        configured=bool(feature.profile.get("preflight")),
        count=len(reports),
        pending=evaluate(feature.profile, None, now) if not reports else None,
        observations=[
            assessment(feature, report, now, conflicts, observations) for report in reports[:limit]
        ],
    )


def git(worktree, *args):
    try:
        result = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "--no-replace-objects",
                "-c",
                "core.fsmonitor=false",
                "-C",
                worktree,
                *args,
            ],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Error("Unable to read the Git checkout.") from exc
    return result.stdout.decode("utf-8", errors="replace").strip() if result.returncode == 0 else None


def matches_checkout(worktree, report):
    head = git(worktree, "rev-parse", "--verify", "HEAD^{commit}")
    target = git(worktree, "rev-parse", "--verify", "--end-of-options", report["target_ref"] + "^{commit}")
    branch = git(worktree, "symbolic-ref", "--quiet", "--short", "HEAD")
    status = git(worktree, "status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=none")
    return (head, target, branch, status) == (report["head"], report["target"], report["branch"], "")


def command(
    store,
    key,
    actor,
    user,
    as_json,
    *,
    source,
    worktree,
    repository,
    coverage_json,
    baseline_json,
    scope,
    junit_xml,
    pr=None,
):
    feature = store.read(key)
    require(feature.key, f"Unknown feature {key}. Run dailies list.")
    require(not junit_xml or source, "--junit-xml requires --from.")
    require(not baseline_json or coverage_json, "--baseline-json requires --coverage-json.")
    require(not scope or coverage_json, "--scope requires --coverage-json.")
    require(
        not coverage_json or source and worktree and scope,
        "--coverage-json requires --from, --worktree and --scope.",
    )
    require(not worktree or repository, "Specify --repository when checking a worktree.")
    require(not pr or source, "--pr requires --from.")
    if source:
        require(feature.profile.get("preflight"), "This issue has no Preflight rules.")
        report = read_receipt(source, store.clock())
        if pr:
            require(report.get("pr", pr_key(pr)) == pr_key(pr), "Different PR in receipt.")
            report = validate_receipt(dict(report, pr=pr_key(pr)), store.clock())
        if report.get("pr"):
            require(
                feature.prs.get(report["pr"], {}).get("head") == report["head"],
                "Record this PR and matching head first.",
            )
        require(report["policy"] == policy_stamp(feature.profile), "This receipt uses a different policy.")
        if worktree:
            require(
                report["repository"] == repository and matches_checkout(worktree, report),
                "Import requires a clean checkout matching the receipt.",
            )
        if coverage_json:
            from .preflight_import import measure

            require(
                "coverage" not in report and "uncovered" not in report,
                "Supply coverage via the receipt or coverage.py, not both.",
            )
            report = validate_receipt(
                measure(report, worktree, coverage_json, baseline_json, scope), store.clock()
            )
        if junit_xml:
            from .preflight_import import junit

            require("tests" not in report, "Supply unit tests via the receipt or JUnit XML, not both.")
            report = validate_receipt(dict(report, tests=junit(junit_xml)), store.clock())
        submitted = report
        store.write(
            key,
            "record",
            actor,
            user=user,
            topic=TOPIC,
            payload=report,
            expected_events=len(feature.events),
        )
        feature = store.read(key)
    result = evidence(feature, store.clock())
    exit_code = 0
    if worktree:
        observations = result["observations"]
        for item in observations:
            report = item["report"]
            item["matches_worktree"] = report["repository"] == repository and matches_checkout(
                worktree, report
            )
            item["checkout"] = "matched" if item["matches_worktree"] else "mismatch"
        matched = [item for item in observations if item["matches_worktree"]]
        result["ready_to_push"] = (
            len(matched) == 1 and matched[0]["ready"] and (not source or matched[0]["report"] == submitted)
        )
        exit_code = 0 if result["ready_to_push"] else 1
    if as_json:
        print(json.dumps(result))
    else:
        print(f"Preflight · {key} · {result['team'] or 'No team policy'}")
        if not result["observations"]:
            print("No saved observations. Import evidence with --from FILE.")
        for item in result["observations"]:
            report = item["report"]
            print(
                f"{report['repository']} · {report['branch']} @ {report['head'][:12]} · {report['observed_at']}"
            )
            print("  Results reported · checkout", item["checkout"], "·", report.get("pr", "No linked PR"))
            for check in item["checks"]:
                print(f"  {check['name']}: {check['state']} ({check['mode']})")
            if item["hold"]:
                print(item["hold"])
        if worktree:
            print(
                "Ready to push."
                if result["ready_to_push"]
                else "Readiness is unverified. Check evidence and Git refs."
            )
    return exit_code
