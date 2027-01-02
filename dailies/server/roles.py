"""What each role may do on a project. The only place that decides it."""

from enum import StrEnum


class Role(StrEnum):
    CLIENT = "client"
    MEMBER = "member"
    MANAGER = "manager"


class Action(StrEnum):
    CLIENT_VIEW = "client-view"
    READ = "read"
    CHANGE = "change"
    REPORT = "report"  # Add the result of a test or CI run.
    APPROVE = "approve"
    PEOPLE = "people"


MEANING = {
    Action.CLIENT_VIEW: "open the client view",
    Action.READ: "read issues and tasks",
    Action.CHANGE: "change issues and tasks",
    Action.REPORT: "add test and CI results",
    Action.APPROVE: "approve milestone plans",
    Action.PEOPLE: "add or remove people",
}

ALLOWED = {
    Role.CLIENT: frozenset({Action.CLIENT_VIEW}),
    Role.MEMBER: frozenset({Action.CLIENT_VIEW, Action.READ, Action.CHANGE, Action.REPORT}),
    Role.MANAGER: frozenset(Action),
}

# Approvals and access stay with people, even when a manager or an owner made the key.
KEY_ALLOWED = frozenset({Action.CLIENT_VIEW, Action.READ, Action.CHANGE, Action.REPORT})
KEY_READ_ONLY = frozenset({Action.CLIENT_VIEW, Action.READ})
# What a key's scope lets it do. A scope that is not listed here lets it do nothing.
KEY_SCOPES = {"read": KEY_READ_ONLY, "write": KEY_ALLOWED, "results": frozenset({Action.REPORT})}


def allowed(owner: bool, role: Role | None) -> frozenset[Action]:
    if owner:
        return frozenset(Action)
    return ALLOWED[role] if role else frozenset()
