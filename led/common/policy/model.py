"""The shape of one catalogue row, as the generated table holds it.

The words come from the header of ``docs/design/policy/actions.yaml``; the
validator in :mod:`led.common.policy.catalogue` refuses any other word.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ActionClass(StrEnum):
    """The risk class of an action, ordered from low to high."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    DERIVED = "derived"

    @property
    def rank(self) -> int:
        return _RANK[self]


_RANK = {ActionClass.LOW: 1, ActionClass.MEDIUM: 2, ActionClass.HIGH: 3, ActionClass.DERIVED: 0}


def highest(*classes: ActionClass) -> ActionClass:
    """The highest of some concrete classes."""
    return max(classes, key=lambda c: c.rank)


class Permission(StrEnum):
    """What the table says one actor may do with one action."""

    ALLOWED = "allowed"
    ALLOWED_WITH_PASSKEY = "allowed_with_passkey"
    NEEDS_APPROVAL = "needs_approval"
    DRAFT_ONLY = "draft_only"
    NEVER = "never"


class ActorKind(StrEnum):
    """The five columns of the ``who`` map."""

    PERSON_OWNER = "person_owner"
    PERSON_OPERATOR = "person_operator"
    PERSON_VIEWER = "person_viewer"
    TOKEN_AGENT = "token_agent"  # noqa: S105 - an actor kind, not a secret
    CONCIERGE = "concierge"

    @property
    def is_person(self) -> bool:
        return self.value.startswith("person_")


class Binding(StrEnum):
    """What a confirmation or an approval covers (``approval_binds_to``)."""

    ACT = "act"
    EXACT_ACT = "exact_act"
    ACT_PREVIEW = "act_preview"
    EFFECTS_EXPANDED = "effects_expanded"
    TASK = "task"
    GRANT = "grant"
    FORGET_SCOPE = "forget_scope"
    APPROVED_REQUEST = "approved_request"
    NONE = "none"


class Channel(StrEnum):
    """Where a request comes in. A catalogue row may be bound to one of the first two."""

    BROWSER = "browser"
    MACHINE = "machine"
    API = "api"


@dataclass(frozen=True)
class Who:
    """One permission per actor kind."""

    person_owner: Permission
    person_operator: Permission
    person_viewer: Permission
    token_agent: Permission
    concierge: Permission

    def of(self, kind: ActorKind) -> Permission:
        value: Permission = getattr(self, kind.value)
        return value


@dataclass(frozen=True)
class Action:
    """One row of the action catalogue."""

    id: str
    module: str
    domain: str
    kind: str
    summary: str
    effects: tuple[str, ...]
    action_class: ActionClass
    derived_from: str | None
    reversible: bool
    undo: str | None
    executor: tuple[str, ...]
    who: Who
    scope: str | None
    approval_binds_to: Binding
    phase: str
    source: str
    channel: Channel | None = None
    space_bound: bool = False
    open_question: str | None = None


@dataclass(frozen=True)
class NotOffered:
    """Something LED deliberately has no action for."""

    what: str
    reason: str
