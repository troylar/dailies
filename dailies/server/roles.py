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
    APPROVE = "approve"
    PEOPLE = "people"


MEANING = {
    Action.CLIENT_VIEW: "open the client view",
    Action.READ: "read issues and tasks",
    Action.CHANGE: "change issues and tasks",
    Action.APPROVE: "approve milestone plans",
    Action.PEOPLE: "add or remove people",
}

ALLOWED = {
    Role.CLIENT: frozenset({Action.CLIENT_VIEW}),
    Role.MEMBER: frozenset({Action.CLIENT_VIEW, Action.READ, Action.CHANGE}),
    Role.MANAGER: frozenset(Action),
}

# Approvals and access stay with people, even when a manager or an owner made the key.
KEY_ALLOWED = frozenset({Action.CLIENT_VIEW, Action.READ, Action.CHANGE})
KEY_READ_ONLY = frozenset({Action.CLIENT_VIEW, Action.READ})


def allowed(owner: bool, role: Role | None) -> frozenset[Action]:
    if owner:
        return frozenset(Action)
    return ALLOWED[role] if role else frozenset()
