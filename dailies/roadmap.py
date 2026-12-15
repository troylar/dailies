"""Planning metadata. Dates are calendar days, independent of event timestamps."""

import re
from datetime import date

from .tracker import require

TOPIC = "dailies.roadmap.v1"
FIELDS = ("rank", "priority", "start", "due")
SORTS = {"roadmap": "rank", "priority": "priority", "start": "start", "due": "due"}
PRIORITIES = ("P0", "P1", "P2", "P3", "P4")


def register(parser):
    parser.add_argument("--rank", type=int, help="positive roadmap position, lower first")
    parser.add_argument("--priority", choices=PRIORITIES)
    parser.add_argument("--start", metavar="YYYY-MM-DD")
    parser.add_argument("--due", metavar="YYYY-MM-DD")
    parser.add_argument("--field", action="append", default=[], metavar="NAME=TEXT")
    parser.add_argument("--clear", action="append", default=[], metavar="NAME")


def valid_day(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def valid(data):
    return (
        isinstance(data, dict)
        and data.keys() <= set(FIELDS)
        and ("rank" not in data or type(data["rank"]) is int and 0 < data["rank"] <= 10**9)
        and ("priority" not in data or data["priority"] in PRIORITIES)
        and all(name not in data or valid_day(data[name]) for name in ("start", "due"))
        and data.get("start", "") <= data.get("due", "9999-12-31")
    )


def custom_name(name):
    return re.fullmatch("[a-z][a-z0-9_-]{0,31}", name) and name not in (*FIELDS, "fields")


def current(events):
    for event in reversed(events):
        if event["kind"] == "record" and event["topic"] == TOPIC and event.get("planning"):
            return event["payload"]
    return {}


def revise(events, options):
    previous = current(events)
    plan = dict(previous)
    custom = dict(plan.pop("fields", {}))
    edits = {name: options[name] for name in FIELDS if options.get(name) is not None}
    for item in options.get("field", []):
        name, _, value = item.partition("=")
        require(
            custom_name(name) and value.strip() and len(value) <= 128 and value.isprintable(),
            "Use a lowercase field name and 1–128 printable characters.",
        )
        require(name not in edits, "Set each field once.")
        edits[name] = value.strip()
    for name in options.get("clear", []):
        require(name not in edits and (name in FIELDS or custom_name(name)), "Invalid or repeated field.")
        edits[name] = None
    for name, value in edits.items():
        target = plan if name in FIELDS else custom
        if value is None:
            target.pop(name, None)
        else:
            target[name] = value
    require(valid(plan), "Use rank 1–1000000000, priority P0–P4 and ordered YYYY-MM-DD dates.")
    require(len(custom) <= 16, "Use at most 16 custom fields.")
    if custom:
        plan["fields"] = custom
    require(plan != previous, "No roadmap changes. Use show to inspect the current plan.")
    return plan


def order(plan, sort, key):
    value = plan.get(SORTS[sort])
    return value is None, value, key


def describe(plan):
    labels = dict(rank="Rank", priority="Priority", start="Start", due="Due")
    values = [f"{labels[k]} {plan[k]}" for k in FIELDS if k in plan]
    values.extend(f"{key}={value}" for key, value in sorted(plan.get("fields", {}).items()))
    return " · ".join(values)


def public(plan):
    return {key: plan[key] for key in FIELDS if key in plan}


def consensus(records, problems):
    """Missing fields abstain. A contradictory pair of dates cannot form a schedule."""
    result = {}
    for field in FIELDS:
        values = {r["roadmap"][field] for r in records if field in r.get("roadmap", {})}
        if len(values) == 1:
            result[field] = values.pop()
        elif values:
            problems.append(f"{field.capitalize()} differs")
    if not valid(result):
        problems.append("Start is after due date")
        del result["start"], result["due"]
    return result
