"""Local and CI evidence for the disposable scale fixture."""

import math
import os
import platform
import statistics
import sys
from pathlib import Path

from dailies.policy import load_yaml

# These are planning targets. Only an explicit team limit can make one blocking.
TARGETS = {"refresh_ms": 100, "write_ms": 50, "search_ms": 100, "initial_ms": 1000, "peak_mib": None}
LABELS = {
    "refresh_ms": "Slowest warm view p95 (ms)",
    "write_ms": "Write p95 (ms)",
    "search_ms": "Search p95 (ms)",
    "initial_ms": "First 10,000-issue portfolio response (ms)",
    "peak_mib": "Peak process RSS (MiB)",
}


def budgets(path: Path) -> dict:
    with path.open("rb") as stream:
        raw = stream.read(16385)
    if len(raw) > 16384:
        raise ValueError("Scale limits must fit in 16 KiB.")
    try:
        data = load_yaml(raw.decode("utf-8"))
    except (LookupError, AttributeError, TypeError, OverflowError) as exc:
        # PyYAML scalar constructors can fail outside its normal YAMLError hierarchy.
        raise ValueError("Invalid YAML scalar in scale limits.") from exc
    if not (
        isinstance(data, dict)
        and data.keys() == {"version", "limits"}
        and type(data["version"]) is int
        and data["version"] == 1
        and isinstance(data["limits"], dict)
    ):
        raise ValueError("Expected scale budget version 1 and a limits mapping.")
    for key, value in data["limits"].items():
        if key not in TARGETS or type(value) not in (int, float) or not 0 < value <= 1_000_000_000:
            raise ValueError("Use a known scale limit and a positive number up to 1 billion.")
    return data["limits"]


def peak_mib():
    if sys.platform not in ("darwin", "linux"):
        return None
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024**2 if sys.platform == "darwin" else 1024) if peak > 0 else None


def distribution(values):
    if not values or not all(math.isfinite(x) and x >= 0 for x in values):
        raise ValueError("Expected nonnegative finite timing samples.")
    return dict(
        samples=len(values),
        min_ms=min(values),
        median_ms=statistics.median(values),
        p95_ms=sorted(values)[math.ceil(len(values) * 0.95) - 1],
        max_ms=max(values),
    )


def view(cold, warm):
    return dict(cold=distribution(cold), warm=distribution(warm))


def evaluate(measurements, limits):
    views = measurements["views"]
    slowest = max(views, key=lambda k: views[k]["warm"]["p95_ms"])
    values = dict(
        refresh_ms=views[slowest]["warm"]["p95_ms"],
        write_ms=measurements["writes"]["p95_ms"],
        search_ms=measurements["search"]["p95_ms"],
        initial_ms=views["large_portfolio"]["cold"]["max_ms"],
        peak_mib=peak_mib(),
    )
    checks = {}
    for name, value in values.items():
        limit = limits.get(name)
        target = TARGETS[name]
        if value is None:
            status = "missing" if limit is not None else "unavailable"
        elif limit is not None:
            status = "pass" if value <= limit else "exceeded"
        elif target is not None:
            status = "within target" if value < target else "review"
        else:
            status = "observed"
        checks[name] = dict(value=value, limit=limit, target=target, status=status)
    return dict(
        schema="dailies.scale.v1",
        platform=sys.platform,
        architecture=platform.machine(),
        python=platform.python_version(),
        logical_cpus=os.cpu_count(),
        measurements=measurements,
        slowest_view=slowest,
        checks=checks,
        passed=not any(c["status"] in ("missing", "exceeded") for c in checks.values()),
    )


def summary(report):
    m = report["measurements"]
    print("## Dailies scale check")
    print(
        f"\n{m['events']:,} events · Python {report['python']} · {report['platform']} · {report['architecture']} · {report['logical_cpus']} logical CPUs"
    )
    print("\nOnly configured limits block a run. Targets are advisory.\n")
    print("| Measurement | Observed | Target | Limit | Result |")
    print("| --- | ---: | ---: | ---: | --- |")
    for key, check in report["checks"].items():
        value = "—" if check["value"] is None else f"{check['value']:.3f}"
        print(
            f"| {LABELS[key]} | {value} | {check['target'] or '—'} | {check['limit'] or '—'} | {check['status']} |"
        )
    print("\n| View | Cold samples | Cold median (ms) | Warm samples | Warm median (ms) | Warm p95 (ms) |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for name, row in m["views"].items():
        w = row["warm"]
        print(
            f"| `{name}` | {row['cold']['samples']} | {row['cold']['median_ms']:.2f} | {w['samples']} | {w['median_ms']:.2f} | {w['p95_ms']:.2f} |"
        )
    print(
        f"\n{m['writes']['samples']} writes · {m['search']['samples']} warm searches · nearest-rank p95 · timings exclude browser rendering."
    )
