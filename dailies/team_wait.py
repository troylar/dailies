"""One foreground wait for an exact local handoff, without sending a reply."""

import json
import time

from . import team_batches, team_compare
from .tracker import Error, require

PENDING = {"empty", "offline", "behind", "gap", "review"}
SCHEMA = "dailies.team-wait.v1"


def wait(
    path: str,
    grant: str,
    recipient_key: str,
    folder: list[str] | None,
    code: str,
    *,
    interval: int,
    timeout: int,
) -> dict:
    """Wait up to timeout seconds. A scan already in progress may finish later."""
    require(folder, "--until requires --folder.")
    require(1 <= timeout <= 3600, "Use a timeout of 1 to 3600 seconds.")
    require(1 <= interval <= 3600, "Use an interval of 1 to 3600 seconds.")
    target = team_compare.parse_expected("receiver", code)
    start = time.monotonic()
    deadline = start + timeout
    last = "starting"
    outcome = "timeout"
    # This is the public boundary for private files, YAML and optional key providers.
    # Fail closed without echoing paths, excerpts or provider diagnostics.
    try:
        for receipt in team_batches.follow(
            path, grant, recipient_key, folder, interval, target=target, deadline=deadline
        ):
            last = receipt["status"]
            if last not in PENDING:
                if last == "matched" and time.monotonic() >= deadline:
                    last = "late-match"
                else:
                    outcome = last
                break
    except Exception:
        raise Error(
            "Handoff stopped. Verify the publisher code, grant, recipient key, vault and exchange folders before retrying."
        ) from None
    return dict(
        schema=SCHEMA,
        status=outcome,
        last_status=last,
        position=int(target[2]),
        elapsed_ms=int((time.monotonic() - start) * 1000),
        delivery="unknown",
    )


def display(result: dict, as_json: bool) -> int:
    """Only an exact in-budget match returns success."""
    status = result["status"]
    if as_json:
        print(json.dumps(result))
    else:
        print("Publisher batch", result["position"], "·", result["elapsed_ms"], "ms")
        if status == "timeout":
            print("Timed out · Last scan", result["last_status"], "· Check folder sync and retry.")
        else:
            print(team_compare.ACTIONS[status])
        print("Local comparison only · Delivery unknown")
    return 0 if status == "matched" else 1
