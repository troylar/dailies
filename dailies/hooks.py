"""Versioned JSON Lines output and opt-in, at-least-once delivery to external tools."""

import json
import shutil
import subprocess
import sys
import time

from . import hook_pauses, hook_scope, privacy, sharing, withdrawals
from .storage import Store
from .tracker import require


def change(event: dict) -> dict:
    """Allowlist the public fields. Future event additions stay private."""
    return dict(
        schema=hook_scope.CHANGE_SCHEMA,
        **{k: event[k] for k in ("id", "seq", "project", "feature", "kind", "at")},
    )


def command(argv: list) -> list:
    """Find tools such as npm on Windows. They are .cmd files, which need their full path to start."""
    if sys.platform != "win32":
        return argv
    return [shutil.which(argv[0]) or argv[0], *argv[1:]]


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
    attempts=1,
    metadata_only=False,
    run=subprocess.run,
    sleep=time.sleep,
):
    """Read committed pages. A hook acknowledges an entire page by exiting zero."""
    require(
        0 <= after < 2**63 and (limit is None or 1 <= limit <= 5000),
        "Expected a nonnegative cursor and a limit of 1–5000.",
    )
    require(1 <= timeout <= 3600, "Expected a timeout between 1 and 3600 seconds.")
    require(type(attempts) is int and 1 <= attempts <= 5, "Choose 1–5 attempts per page.")
    require(not metadata_only or project, "Choose --project for metadata-only delivery.")
    generation = sharing.permit(store)
    kinds = sorted(set(kind or []))
    if name:
        require(argv, "Supply a trusted hook command after --.")
        # Legacy subscriptions store a list of kinds. An object cannot match
        # any legacy dispatch, even when no kind filters were supplied.
        selector = {"schema": hook_scope.CHANGE_SCHEMA, "kinds": kinds} if metadata_only else kinds
        selection = json.dumps([project, feature, selector])
        privacy.screen((name, project, feature, kinds), "hook selection")
        hook_generation = hook_pauses.permit(store.db, name)
        after = store.checkpoint(name, selection)

    def check_publication():
        sharing.permit(store, generation)
        if name:
            hook_pauses.permit(store.db, name, hook_generation)

    # Bound one-shot runs even when a consumer appends a new observation.
    end = store.latest_sequence() if not follow else None
    if limit is not None and not follow:
        end = min(end, after + limit)
    while follow or after < end:
        check_publication()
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
            if metadata_only:
                entries = [change(e) for e in entries]
            privacy.screen(entries, "outbound events")
            payload = "".join(json.dumps(e, ensure_ascii=False, allow_nan=False) + "\n" for e in entries)
            if name:
                attempt = 1
                while True:
                    if not metadata_only:
                        hook_scope.prepare(store, name, entries)
                    check_publication()
                    try:
                        result = run(
                            command(argv), input=payload.encode("utf-8"), timeout=timeout, check=False
                        )
                    except subprocess.TimeoutExpired:
                        failure = "timed out"
                    else:
                        if result.returncode == 0:
                            break
                        failure = f"exited {result.returncode}"
                    require(attempt < attempts, f"Hook {name} {failure}. Checkpoint unchanged.")
                    sleep(2 ** (attempt - 1))
                    attempt += 1
                    check_publication()
                    require(
                        store.checkpoint(name, selection) == after, "Hook checkpoint changed during retry."
                    )
                    require(
                        store.event_batch(after, len(page)) == page,
                        "Source page changed. Restart delivery.",
                    )
                    privacy.screen(entries, "outbound events")
            else:
                check_publication()
                sys.stdout.write(payload)
                sys.stdout.flush()
        if page:
            cursor = page[-1]["seq"]
            if name:
                # Only callback entries from a successful invocation count. The
                # page can also contain filtered events that advanced the cursor.
                accepted = tuple(
                    e["seq"]
                    for e in entries
                    if not metadata_only
                    and e["kind"] == "record"
                    and e["data"].get("topic") == withdrawals.TOPIC
                )
                store.acknowledge(
                    name,
                    after,
                    cursor,
                    accepted=accepted,
                    check_scan=None if entries else check_publication,
                )
            after = cursor
        elif not follow:
            return
        if follow and len(page) < size:
            sleep(0.5)


def receipt(store, name, as_json):
    row = store.db.execute("SELECT selection,seq FROM hook_cursors WHERE name=?", (name,)).fetchone()
    require(row, "Unknown hook. Check the subscription name.")
    project, feature, selector = json.loads(row[0])
    kinds, metadata_only = hook_scope.decode_selector(selector)
    info = dict(
        schema="dailies.hook-receipt.v1",
        name=name,
        scanned_through=row[1],
        project=project,
        feature=feature,
        kinds=kinds,
    )
    if metadata_only:
        info.update(schema="dailies.hook-receipt.v2", event_schema=hook_scope.CHANGE_SCHEMA)
    privacy.screen(info, "hook receipt")
    if as_json:
        print(json.dumps(info))
        return
    print(name, "· scanned through", row[1])
    print("Project", project or "all", "· issue", feature or "all", "· kinds", ", ".join(kinds) or "all")
    if metadata_only:
        print("Metadata only ·", hook_scope.CHANGE_SCHEMA)
    print("Includes filtered events. Downstream processing unverified.")
