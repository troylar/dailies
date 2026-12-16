"""Local shift journal. Names record claims, not authenticated identities."""

import json
import time
import uuid

from . import handoff
from .display import clock, duration
from .tracker import require

TOPIC = "dailies.shift.v1"
ENDING = {"decline", "cancel", "ack"}
OPEN = {"request", "reassign", "receive", "clarify"}
# Allowed preceding steps and actor for every transition after the initial request.
RULES = {
    "receive": ({"request", "reassign"}, "recipient"),
    "accept": ({"receive"}, "recipient"),
    "clarify": ({"receive"}, "recipient"),
    "decline": (OPEN, "recipient"),
    "cancel": (OPEN, "sender"),
    "reassign": (OPEN, "sender"),
    "return": ({"accept", "return"}, "recipient"),
    "ack": ({"return"}, "sender"),
}
REVIEW = {"request", "reassign", "accept", "return", "ack"}
TEXT = {"request", "reassign", "clarify", "return"}


def next_actor(operation: str, sender: str, recipient: str) -> str | None:
    """The local participant responsible for the current receipt, if still open."""
    if operation in ("clarify", "return"):
        return sender
    if operation in ("request", "reassign", "receive", "accept"):
        return recipient
    return None


def prompt(operation: str, mode: str) -> str:
    """Label the current action without including the private shift message."""
    if operation in ("request", "reassign"):
        return "Review an ownership transfer" if mode == "transfer" else "Review a verification request"
    return {
        "receive": "Decide whether to accept the handoff",
        "clarify": "Answer the handoff question",
        "accept": "Return the handoff result",
        "return": "Review and acknowledge the result",
    }.get(operation, "Handoff closed")


def register(parser):
    parser.add_argument("operation", nargs="?", choices=("status", "request", *RULES), default="status")
    parser.add_argument("--receipt", help="latest receipt for this issue")
    parser.add_argument("--pin", help="plan pin you reviewed locally")
    parser.add_argument("--mode", choices=("verify", "transfer"))
    parser.add_argument("--to", help="recipient label")
    parser.add_argument("--message", help="next action, question or return summary")


def journal(feature):
    return [event["payload"] for event in feature.events if event.get("shift")]


def status(feature):
    require(feature.key, "Unknown issue.")
    history = journal(feature)
    return dict(current=history[-1] if history else None, history=history[-20:], total=len(history))


def elapsed(start, end):
    return int(end - start) if end >= start else None


def timing(state, now):
    """Return a snapshot without adding moving fields to the receipt journal."""
    if not state:
        return {}
    closed = state["operation"] in ENDING
    return dict(
        elapsed_seconds=elapsed(state["requested"], state["at"] if closed else now),
        action_seconds=None if closed else elapsed(state["at"], now),
        next_actor=next_actor(state["operation"], state["sender"], state["recipient"]),
        prompt=prompt(state["operation"], state["mode"]),
    )


def age(seconds):
    return duration(seconds) if seconds is not None else "unknown"


def transition(
    store, feature, at, *, operation, user, receipt=None, pin=None, mode=None, to=None, message=None
):
    previous = status(feature)["current"]
    require(receipt == (previous and previous["receipt"]), "Shift changed. Read the latest receipt.")
    require(
        user and user.strip() == user and user.isprintable() and len(user) <= 96, "Choose a user label."
    )
    require(operation == "request" or operation in RULES, "Unknown shift action.")
    require(not mode or operation == "request", "Set the mode when requesting.")
    require(not to or operation in ("request", "reassign"), "Unexpected recipient.")
    require(not message or operation in TEXT, "Unexpected shift message.")
    if operation in TEXT:
        require(
            message and message.strip() and message.isprintable() and len(message) <= 320,
            "Use a short, single-line message.",
        )
    if operation == "request":
        require(not previous or previous["operation"] in ENDING, "A shift is already open.")
        owner = previous["owner"] if previous else feature.events[0].get("user") or user
        require(user == owner, "Only the recorded owner can request a shift.")
        require(mode in ("verify", "transfer"), "Choose verify or transfer.")
        state = dict(owner=owner, sender=user, mode=mode, original_pin=pin, requested=at)
    else:
        allowed, role = RULES[operation]
        require(previous and previous["operation"] in allowed, "Invalid shift transition.")
        require(previous[role] == user, "This step belongs to a different participant.")
        state = dict(previous)
    if operation in ("request", "reassign"):
        require(
            to
            and to.strip() == to
            and to.isprintable()
            and len(to) <= 96
            and to.casefold() != user.casefold(),
            "Choose a different recipient.",
        )
        state.update(recipient=to, next_action=message, request_pin=pin)
    if operation in REVIEW:
        require(
            pin and not handoff.preview(store, feature.key, pin)["outdated"],
            "Review the current plan and supply its pin.",
        )
        if operation in ("accept", "ack"):
            reference = state["request_pin"] if operation == "accept" else state["return_pin"]
            require(
                not handoff.preview(store, feature.key, reference)["outdated"],
                "Plan changed. Refresh the request or return before proceeding.",
            )
        state["pin"] = pin
    else:
        require(not pin, "This action does not take a pin.")
    if operation == "accept":
        state["accepted"] = at
        if state["mode"] == "transfer":
            state["owner"] = user
    if operation == "return":
        state["return_pin"] = pin
    return dict(state, operation=operation, by=user, at=at, message=message, receipt=uuid.uuid4().hex)


def command(store, key, actor, user, as_json, **opts):
    operation = opts.pop("operation")
    if operation == "status":
        require(not any(opts.values()), "Status does not take change options.")
        result = status(store.read(key))
    else:
        entry = store.write(key, "shift", actor, user=user, operation=operation, **opts)[0]["payload"]
        result = {"current": entry}
    result.update(timing(result["current"], time.time()))
    if as_json:
        print(json.dumps(result))
        return
    state = result["current"]
    if not state:
        print("No shift recorded.")
        return
    print(f"Local {state['mode']} · {state['operation']} · accountable owner {state['owner']}")
    print(f"{state['sender']} → {state['recipient']} · Handoff elapsed {age(result['elapsed_seconds'])}")
    print(result["prompt"])
    if result["next_actor"]:
        print(f"Next · {result['next_actor']} · Action open {age(result['action_seconds'])}")
        print(state["message"] or state["next_action"])
    if operation == "status":
        for item in result["history"]:
            print(
                clock(item["at"], "%Y-%m-%d %H:%M:%S %z"),
                item["by"],
                item["operation"],
                item["message"] or "",
                item["receipt"],
            )
    print("Reviewed pin", state["pin"])
    print("Receipt", state["receipt"])
