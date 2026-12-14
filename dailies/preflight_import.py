"""Translate coverage.py reports for the revisions named in a Preflight receipt."""

import json
import re
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import policy
from .preflight import git
from .tracker import Error, require

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
MAX_REPORT = 16 * 1024 * 1024


def read_json(path):
    try:
        with Path(path).expanduser().open("rb") as stream:
            data = stream.read(MAX_REPORT + 1)
        require(len(data) <= MAX_REPORT, "Coverage report exceeds 16 MiB.")
        document = json.loads(data, object_pairs_hook=policy.unique_object)
    except (OSError, ValueError, RecursionError) as exc:
        raise Error("Cannot read the coverage.py JSON report.") from exc
    require(
        isinstance(document, dict) and {"files", "totals"} <= document.keys(),
        "Expected coverage.py JSON with files and totals.",
    )
    return document


def changed_ranges(patch):
    """Read new-side hunk ranges from a zero-context, no-renames Git diff."""
    ranges = {}
    path = None
    in_hunks = False
    for line in patch.splitlines():
        if line.startswith("diff --git "):
            path = None
            in_hunks = False
        if not in_hunks and line.startswith("+++ "):
            if line == "+++ /dev/null":
                continue
            require(line.startswith("+++ b/"), "Unsupported quoted path. Import a normalized receipt.")
            path = line[6:].removesuffix("\t")
        if match := HUNK.match(line):
            in_hunks = True
            start = int(match[1])
            amount = int(match[2] or "1")
            if amount:
                require(path, "A changed hunk has no supported path.")
                ranges.setdefault(path, []).append(range(start, start + amount))
    return ranges


def metrics(head, baseline, scope):
    coverage = {}
    for name, covered, total in (
        ("repository_lines", "covered_lines", "num_statements"),
        ("repository_branches", "covered_branches", "num_branches"),
    ):
        new = head["totals"]
        if covered not in new:
            continue
        coverage[name] = dict(head=[new[covered], new.get(total)], scope=scope)
        if baseline is not None:
            old = baseline["totals"]
            require(
                covered in old and total in old, "Baseline instrumentation differs from the head report."
            )
            coverage[name]["target"] = [old[covered], old[total]]
    return coverage


def measure(report, worktree, source, baseline, scope):
    head = read_json(source)
    old = read_json(baseline) if baseline else None
    merge_base = git(worktree, "merge-base", report["target"], report["head"])
    require(merge_base, "Target and head need a local merge base.")
    patch = git(
        worktree,
        "diff",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        "--unified=0",
        merge_base,
        report["head"],
        "--",
    )
    require(patch is not None, "Could not read the changed lines.")
    try:
        coverage = metrics(head, old, scope)
        ranges = changed_ranges(patch)
        files = head["files"]
        require(isinstance(files, dict), "Expected a map of coverage files.")
        uncovered = []
        covered = missed = 0
        if (
            not re.search(r"^Binary files .* differ$", patch, re.MULTILINE)
            and ranges.keys() <= files.keys()
        ):
            for path, changed in ranges.items():
                for field in ("executed_lines", "missing_lines"):
                    lines = files[path][field]
                    require(
                        isinstance(lines, list) and all(type(n) is int and n > 0 for n in lines),
                        "Expected positive coverage line numbers.",
                    )
                    selected = {line for line in lines if any(line in span for span in changed)}
                    if field == "executed_lines":
                        covered += len(selected)
                    else:
                        missed += len(selected)
                        uncovered.extend([path, line] for line in sorted(selected)[: 50 - len(uncovered)])
            coverage["changed_lines"] = dict(head=[covered, covered + missed], scope=scope)
    except (AttributeError, KeyError, TypeError) as exc:
        raise Error("Invalid file or totals data in coverage.py report.") from exc
    return dict(report, coverage=coverage, uncovered=uncovered)


def junit(path):
    """Count cases once, including errors as failures, and sum case duration."""
    try:
        with Path(path).expanduser().open("rb") as stream:
            raw = stream.read(MAX_REPORT + 1)
        require(len(raw) <= MAX_REPORT, "JUnit report exceeds 16 MiB.")
        source = raw.decode("utf-8")
        require(
            not re.search(r"<!\s*(?:DOCTYPE|ENTITY)", source, re.IGNORECASE),
            "JUnit XML must not declare a DTD or entities.",
        )
        root = ET.fromstring(source)
        require(root.tag in ("testsuite", "testsuites"), "Expected JUnit testsuite or testsuites.")
        result = dict(passed=0, failed=0, skipped=0)
        duration = Decimal(0)
        for case in root.iter("testcase"):
            children = {child.tag for child in case}
            status = (
                "failed"
                if children & {"failure", "error"}
                else "skipped"
                if "skipped" in children
                else "passed"
            )
            result[status] += 1
            elapsed = Decimal(case.get("time", "0"))
            require(elapsed.is_finite() and 0 <= elapsed <= 10**6, "Invalid JUnit case duration.")
            duration += elapsed
        for suite in root.iter():
            if suite.tag not in ("testsuites", "testsuite"):
                continue
            cases = list(suite.iter("testcase"))
            declared = {"tests": len(cases)}
            for tag, name in (("failure", "failures"), ("error", "errors"), ("skipped", "skipped")):
                declared[name] = sum(case.find(tag) is not None for case in cases)
            require(
                all(
                    name not in suite.attrib or suite.get(name) == str(value)
                    for name, value in declared.items()
                ),
                "JUnit suite counts disagree with its test cases.",
            )
        return dict(result, duration_ms=int(duration * 1000))
    except (OSError, UnicodeError, ET.ParseError, InvalidOperation) as exc:
        raise Error("Cannot read the JUnit XML report.") from exc
