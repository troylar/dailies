"""Versioned JSON Lines output and opt-in, at-least-once delivery to external tools."""

import json
import subprocess
import sys
import time

from . import hook_scope, privacy, sharing
from .storage import Store
from .tracker import Error, require


def dispatch(
    store: Store,
    argv: list,
    *,
    name=None,
    after=0,
    limit=None,
    project=None,
    feature=None,
    kind=None,
    follow=False,
    timeout=30,
    run=subprocess.run,
    sleep=time.sleep,
):
    """Read committed pages. A hook acknowledges an entire page by exiting zero."""
    require(
        0 <= after < 2**63 and (limit is None or 1 <= limit <= 5000),
        "Expected a nonnegative cursor and a limit of 1–5000.",
    )
    require(1 <= timeout <= 3600, "Expected a timeout between 1 and 3600 seconds.")
    generation = sharing.permit(store)
    kinds = sorted(set(kind or []))
    if name:
        require(argv, "Supply a trusted hook command after --.")
        selection = json.dumps([project, feature, kinds])
        privacy.screen((name, project, feature, kinds), "hook selection")
        after = store.checkpoint(name, selection)
    # Bound one-shot runs even when a consumer appends a new observation.
    end = store.latest_sequence() if not follow else None
    if limit is not None and not follow:
        end = min(end, after + limit)
    while follow or after < end:
        sharing.permit(store, generation)
        size = (limit or 250) if follow else min(250, end - after)
        page = store.event_batch(after, size)
        entries = [
            e
            for e in page
            if (not project or project == e["project"])
            and (not feature or feature == e["feature"])
            and (not kinds or e["kind"] in kinds)
        ]
        if entries:
            privacy.screen(entries, "outbound events")
            payload = "".join(json.dumps(e, ensure_ascii=False, allow_nan=False) + "\n" for e in entries)
            if name:
                hook_scope.prepare(store, name, entries)
                sharing.permit(store, generation)
                try:
                    result = run(argv, input=payload.encode("utf-8"), timeout=timeout, check=False)
                except subprocess.TimeoutExpired as exc:
                    raise Error(f"Hook {name} timed out. Checkpoint unchanged.") from exc
                require(
                    result.returncode == 0, f"Hook {name} exited {result.returncode}. Checkpoint unchanged."
                )
            else:
                sharing.permit(store, generation)
                sys.stdout.write(payload)
                sys.stdout.flush()
        if page:
            cursor = page[-1]["seq"]
            if name:
                store.acknowledge(name, after, cursor)
            after = cursor
        elif not follow:
            return
        if follow and len(page) < size:
            sleep(0.5)
