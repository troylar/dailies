"""Conditional workflow effort estimates from recorded, comparable runs."""

import json
from itertools import groupby, islice
from threading import Lock

from . import reports
from .tracker import Feature, merged

SAMPLE_SIZE = 10
HISTORY_LIMIT = 60


def remaining_mix(feature):
    leaves = [task for task in feature.leaves() if task.status != "done"]
    tests = sum(task.test for task in leaves)
    return len(leaves) - tests, tests


def pending_steps(flow):
    return [name for name in flow.names if flow.status(name) != "ok" or flow.current.get("name") == name]


def comparable_sample(feature, lane, names, checkpoint, mix, profile):
    flow = feature.flows.get(lane)
    if not flow or flow.names != names or feature.profile.get("digest") != profile:
        return None
    if pending_steps(flow):
        return None
    index = names.index(checkpoint)
    remaining = set(names[index:])
    attempts = [item for item in flow.attempts if item["name"] in remaining]
    entry = next(
        i
        for i, event in enumerate(feature.events)
        if event["kind"] == "begin" and event["lane"] == lane and event["name"] == checkpoint
    )
    before = Feature(islice(feature.events, entry))
    if remaining_mix(before) != mix or pending_steps(before.flows[lane]) != names[index:]:
        return None
    sequence = [name for name, _ in groupby(flow.attempts, key=lambda step: step["name"])]
    if sequence != names:
        return None
    started = feature.events[entry]["at"]
    if any(item["at"] < started or item["outcome"] == "stopped" for item in attempts):
        return None
    spans = [span for item in attempts for span in item["pieces"]]
    seconds = merged(spans, started)
    if not seconds:
        return None
    return {"key": feature.key, "seconds": seconds, "finished": max(item["end"] for item in attempts)}


class ForecastHistory:
    """Reuse comparison results while refreshing the current forecast."""

    def __init__(self):
        self.lock = Lock()
        self.context = None
        self.records = {}

    def read(self, store, feature, lane, flow, checkpoint, mix, spent, source):
        profile = feature.profile.get("digest")
        context = (source, feature.project, lane, tuple(flow.names), checkpoint, mix, profile)
        rows = store.db.execute(
            "SELECT feature,revision,samples FROM summaries WHERE project=? AND feature<>? AND samples<>'[]' "
            "ORDER BY revision DESC LIMIT ?",
            (feature.project, feature.key, HISTORY_LIMIT),
        )
        matches = []
        screened = exhausted = 0
        with self.lock:
            previous = self.records if self.context == context else {}
            current = {}
            for key, revision, raw in rows:
                screened += 1
                cached = previous.get(key)
                if cached and cached[0] == revision:
                    sample = cached[1]
                elif any((a, b) == (lane, checkpoint) for a, b, _ in json.loads(raw)):
                    sample = comparable_sample(store.read(key), lane, flow.names, checkpoint, mix, profile)
                else:
                    sample = None
                current[key] = (revision, sample)
                if sample is None:
                    continue
                if sample["seconds"] <= spent:
                    exhausted += 1
                    continue
                matches.append(dict(sample, seconds=sample["seconds"] - spent))
            self.context, self.records = context, current
        matches.sort(key=lambda item: (item["finished"], item["key"]), reverse=True)
        return matches[:SAMPLE_SIZE], screened, exhausted


def forecast(store, feature, now, hypothetical, history, source):
    summary = reports.overview(feature, now)
    mix = remaining_mix(feature)
    result = {
        "key": feature.key,
        "title": feature.title,
        "project": feature.project,
        "status": summary["status"],
        "blocked": summary["blocked"],
        "tasksLeft": sum(mix),
        "testsLeft": mix[1],
        "delivery": summary["delivery"],
        "required": SAMPLE_SIZE,
    }

    if summary["status"] == "delivered":
        return dict(result, reason="complete")
    pending = [(name, flow) for name, flow in feature.flows.items() if pending_steps(flow)]
    held = summary["status"] in ("blocked", "waiting")
    if feature.paused:
        return dict(result, reason="paused")
    if summary["status"] == "stale":
        return dict(result, reason="stale")
    active_lanes = sum(bool(flow.current) for flow in feature.flows.values())
    if len(pending) > 1 or active_lanes > 1 or len(summary["running"]) > 1:
        return dict(result, reason="parallel")
    if not pending:
        return dict(
            result,
            reason="complete"
            if not active_lanes and any(f.names for f in feature.flows.values())
            else "unplanned",
        )

    lane, flow = pending[0]
    checkpoint = pending_steps(flow)[0]
    if active_lanes and not flow.current:
        return dict(result, reason="parallel")
    held = held or flow.status(checkpoint) in ("failed", "stopped") and not flow.current
    result.update(
        lane=lane, checkpoint=checkpoint, canSimulate=held, hypothetical=bool(hypothetical and held)
    )
    if held and not hypothetical:
        return dict(result, reason="blocked")
    if pending_steps(flow) != flow.names[flow.names.index(checkpoint) :] or (
        flow.current and flow.current["name"] != checkpoint
    ):
        return dict(result, reason="sequence")
    spent = sum(attempt["seconds"] for attempt in flow.attempts if attempt["name"] == checkpoint)
    if flow.current:
        spent += flow.open(now)["seconds"]
    samples, screened, exhausted = history.read(store, feature, lane, flow, checkpoint, mix, spent, source)
    result.update(samples=samples, screened=screened, exhausted=exhausted, spent=spent)
    if len(samples) < SAMPLE_SIZE:
        return dict(result, reason="learning")
    ordered = sorted(sample["seconds"] for sample in samples)
    return dict(result, reason="estimated", p50=ordered[4], p80=ordered[7])
