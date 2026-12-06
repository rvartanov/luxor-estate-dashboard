"""The one policy function: :func:`decide`.

Every request to change something becomes an :class:`Act` and goes through
:func:`decide` (design principle 3). The answer is a :class:`Decision`:

- ``allow``;
- ``allow_with_passkey``: allowed after a fresh passkey confirmation of this
  exact act; ``Decision.digest`` is what the confirmation must sign;
- ``needs_approval``: a person must approve the request in a signed-in browser
  session; the approval binds to ``Decision.digest``;
- ``draft_only``: the actor may only propose it as a card;
- ``refuse``: with a stable reason code and texts in English and Dutch.

The order of the checks is fixed. **Access comes first**: an actor that may
not read the target gets ``not_found``, the same answer as for a target that
does not exist, before anything about the action is looked at. Then the action
itself (known, offered, switched on in this phase), the actor (active, and
what the table allows it), the channel, the class of a derived action, the scope,
and last the confirmation or approval.

The policy never trusts text (principle 4): only the actor object, built by
the gateway from a signed-in session or a checked token, carries rights.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol

from led.common.i18n import translate
from led.common.policy.catalogue import GRANT_SCOPES
from led.common.policy.derived import RULES, ClassUnknownError, NotOfferedError
from led.common.policy.model import (
    Action,
    ActionClass,
    ActorKind,
    Binding,
    Channel,
    Permission,
)
from led.common.policy.table import ACTIONS, NOT_OFFERED

TABLE: Mapping[str, Action] = MappingProxyType({a.id: a for a in ACTIONS})
NOT_OFFERED_IDS = frozenset(n.what for n in NOT_OFFERED)
if len(TABLE) != len(ACTIONS):  # pragma: no cover - the generator refuses duplicates
    raise RuntimeError("the policy table has a duplicate action id")

# Phase 1 switches on only the actions of phase 1. Later phases add to the set.
PHASE_1 = frozenset({"1"})
# The Concierge is not an actor until phase 4: before that, it is refused.
CONCIERGE_PHASE = "4"

DIGEST_FORMAT = "led-act-1"


# -- actors -------------------------------------------------------------------


class Role(StrEnum):
    OWNER = "owner"
    OPERATOR = "operator"
    VIEWER = "viewer"


_ROLE_KIND = {
    Role.OWNER: ActorKind.PERSON_OWNER,
    Role.OPERATOR: ActorKind.PERSON_OPERATOR,
    Role.VIEWER: ActorKind.PERSON_VIEWER,
}


@dataclass(frozen=True)
class Person:
    """A signed-in person with an account role."""

    id: str
    role: Role

    @property
    def kind(self) -> ActorKind:
        return _ROLE_KIND[self.role]

    @property
    def ref(self) -> str:
        return f"person:{self.id}"


class TokenKind(StrEnum):
    AGENT = "agent"
    SERVICE = "service"
    PERSONAL = "personal"


@dataclass(frozen=True)
class Token:
    """A checked gateway token: agent, service or personal.

    A personal token acts for a person and never has more rights than that
    person's role (``acting_for``).
    """

    id: str
    scopes: frozenset[str]
    token_kind: TokenKind = TokenKind.AGENT
    acting_for: Role | None = None

    def __post_init__(self) -> None:
        if (self.token_kind == TokenKind.PERSONAL) != (self.acting_for is not None):
            raise ValueError("acting_for is set for a personal token, and only for one")

    @property
    def kind(self) -> ActorKind:
        return ActorKind.TOKEN_AGENT

    @property
    def ref(self) -> str:
        return f"token:{self.id}"


class ConciergeMode(StrEnum):
    OFF = "off"
    PROPOSE = "propose"
    AUTONOMOUS = "autonomous"


@dataclass(frozen=True)
class Concierge:
    """The Concierge, acting through its own agent token.

    ``autonomous`` is the list of low actions it may do itself in mode
    Autonomous (``autonomy.rule.add``); anything else becomes a proposal.
    """

    token_id: str
    scopes: frozenset[str]
    mode: ConciergeMode = ConciergeMode.PROPOSE
    autonomous: frozenset[str] = frozenset()

    @property
    def kind(self) -> ActorKind:
        return ActorKind.CONCIERGE

    @property
    def ref(self) -> str:
        return f"concierge:{self.token_id}"


Actor = Person | Token | Concierge


# -- the act ------------------------------------------------------------------


@dataclass(frozen=True)
class Target:
    """What the act is about. ``space_members`` is set for things in a Memory space."""

    kind: str
    id: str
    space_members: frozenset[str] | None = None

    def __post_init__(self) -> None:
        for name, value in (("kind", self.kind), ("id", self.id)):
            if not value or len(value) > 200:
                raise ValueError(f"target {name} must be 1 to 200 characters")

    @property
    def ref(self) -> str:
        return f"{self.kind}:{self.id}"


@dataclass(frozen=True)
class Act:
    """One requested act: the action, its target and everything it would set.

    ``parameters`` are what the act sets or starts; for a derived action they
    hold what its class rule reads (``expanded_effects`` for a scene).
    ``shown`` holds what a person is shown besides the parameters and what the
    binding needs: ``preview_digest`` (act_preview), ``task``, ``grant``,
    ``forget_scope`` or ``request_digest`` (approved_request).
    """

    action_id: str
    target: Target
    parameters: Mapping[str, object] = field(default_factory=dict)
    revision: str | None = None
    expires_at: str | None = None
    shown: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.action_id or len(self.action_id) > 128:
            raise ValueError("an action id is 1 to 128 characters")


# What each binding needs beyond the act itself, and where it is read from.
BINDING_NEEDS: Mapping[Binding, tuple[str, str] | None] = {
    Binding.ACT: None,
    Binding.ACT_PREVIEW: ("shown", "preview_digest"),
    Binding.EFFECTS_EXPANDED: ("parameters", "expanded_effects"),
    Binding.TASK: ("shown", "task"),
    Binding.GRANT: ("shown", "grant"),
    Binding.FORGET_SCOPE: ("shown", "forget_scope"),
    Binding.APPROVED_REQUEST: ("shown", "request_digest"),
}


class IncompleteActError(ValueError):
    """The act lacks what its binding covers, so nothing can be bound to it."""


def act_digest(action: Action, act: Act, requester: str) -> str:
    """The digest a passkey confirmation or an approval binds to.

    It covers the action, the target, every parameter (for a scene: the whole
    expanded set of effects), the object revision, the requester, the expiry
    and what was shown. Any change gives another digest, which voids an
    approval given for the old one.
    """
    binding = action.approval_binds_to
    if binding == Binding.NONE:
        raise IncompleteActError(f"{action.id} binds to nothing")
    need = BINDING_NEEDS[binding]
    if need is not None:
        where, key = need
        source = act.parameters if where == "parameters" else act.shown
        if source.get(key) in (None, "", [], {}):
            raise IncompleteActError(f"{action.id} binds to {binding}: {where}.{key} is missing")
    canonical = json.dumps(
        {
            "format": DIGEST_FORMAT,
            "binds_to": binding.value,
            "action": act.action_id,
            "target": {"kind": act.target.kind, "id": act.target.id},
            "parameters": dict(act.parameters),
            "revision": act.revision,
            "requester": requester,
            "expires_at": act.expires_at,
            "shown": dict(act.shown),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Approval:
    """A person's approval of one request, bound to the digest of the act.

    It is made in a signed-in browser session (``approval.grant``); with a
    passkey confirmation for medium and high acts. It holds only for the exact
    act it was given for: when anything in the act changes, the digest
    differs and the approval is void.
    """

    action_id: str
    digest: str
    requester: str
    approved_by: str
    expires_at: datetime
    passkey_confirmed: bool


def approve(
    action: Action,
    act: Act,
    requester: str,
    approved_by: Person,
    expires_at: datetime,
    passkey_confirmed: bool,
) -> Approval:
    """Record an approval for the act exactly as it was shown."""
    return Approval(
        action_id=act.action_id,
        digest=act_digest(action, act, requester),
        requester=requester,
        approved_by=approved_by.ref,
        expires_at=expires_at,
        passkey_confirmed=passkey_confirmed,
    )


def approval_holds(
    approval: Approval,
    action: Action,
    act: Act,
    requester: str,
    action_class: ActionClass,
    now: datetime,
) -> bool:
    """Whether an approval still covers this act, compared again at run time."""
    try:
        digest = act_digest(action, act, requester)
    except IncompleteActError:
        return False
    if action_class in (ActionClass.MEDIUM, ActionClass.HIGH) and not approval.passkey_confirmed:
        return False
    return (
        approval.action_id == act.action_id
        and approval.requester == requester
        and approval.digest == digest
        and now < approval.expires_at
    )


# -- the context and the decision -----------------------------------------


class ReadAccess(Protocol):
    """Answers whether an actor may read a target. Unknown targets read as False."""

    def may_read(self, actor: Actor, target: Target) -> bool: ...


@dataclass(frozen=True)
class Context:
    """Everything around a request that is not the actor or the act.

    ``confirmed_digest`` is set only by the executor after it verified a fresh
    passkey signature over that digest (02 Fresh confirmation).
    """

    access: ReadAccess
    channel: Channel
    phases: frozenset[str] = PHASE_1
    approval: Approval | None = None
    confirmed_digest: str | None = None
    now: datetime | None = None


class Outcome(StrEnum):
    ALLOW = "allow"
    ALLOW_WITH_PASSKEY = "allow_with_passkey"
    NEEDS_APPROVAL = "needs_approval"
    DRAFT_ONLY = "draft_only"
    REFUSE = "refuse"


class Reason(StrEnum):
    """Stable, machine-readable reason codes. Each has a text in English and Dutch."""

    # refusals
    NOT_FOUND = "not_found"
    UNKNOWN_ACTION = "unknown_action"
    NOT_OFFERED = "not_offered"
    NOT_IN_THIS_PHASE = "not_in_this_phase"
    ACTOR_NOT_ACTIVE = "actor_not_active"
    NOT_PERMITTED = "not_permitted"
    WRONG_CHANNEL = "wrong_channel"
    SCOPE_MISSING = "scope_missing"
    CONCIERGE_OFF = "concierge_off"
    CLASS_UNKNOWN = "class_unknown"
    TOO_HIGH_FOR_ACTOR = "too_high_for_actor"
    ACT_INCOMPLETE = "act_incomplete"
    NOT_AVAILABLE = "not_available"
    # notes on other outcomes
    CONFIRMED = "confirmed"
    APPROVED = "approved"
    APPROVAL_VOID = "approval_void"

    @property
    def i18n_key(self) -> str:
        return f"policy.reason.{self.value}"


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    action_id: str
    reason: Reason | None = None
    action_class: ActionClass | None = None
    digest: str | None = None

    @property
    def allowed(self) -> bool:
        return self.outcome == Outcome.ALLOW

    @property
    def i18n_key(self) -> str | None:
        return self.reason.i18n_key if self.reason else None

    def explain(self, language: str = "en") -> str:
        """The reason in plain words, or an empty text when there is none."""
        return translate(self.reason.i18n_key, language) if self.reason else ""


def _refuse(act: Act, reason: Reason, action_class: ActionClass | None = None) -> Decision:
    return Decision(Outcome.REFUSE, act.action_id, reason, action_class)


# -- scopes ---------------------------------------------------------------------


def scope_covers(held: str, needed: str) -> bool:
    """Whether a held scope covers the scope an action needs.

    Exact names match. A ``<name>`` segment in the needed scope (such as
    ``signals:raise:<source>``) is matched by any one concrete segment; the
    object check that follows (is this source registered for the thing) is
    part of access. A vault or Memory grant is covered only by the same grant.
    """
    if needed in GRANT_SCOPES:
        return held == needed
    want, have = needed.split(":"), held.split(":")
    if len(want) != len(have):
        return False
    for w, h in zip(want, have, strict=True):
        if w.startswith("<") and w.endswith(">"):
            if not h or h.startswith("<"):
                return False
        elif w != h:
            return False
    return True


def holds_scope(scopes: frozenset[str], needed: str | None) -> bool:
    return needed is not None and any(scope_covers(s, needed) for s in scopes)


# -- the policy function ------------------------------------------------------

_ORDER = {
    Permission.NEVER: 0,
    Permission.DRAFT_ONLY: 1,
    Permission.NEEDS_APPROVAL: 2,
    Permission.ALLOWED_WITH_PASSKEY: 3,
    Permission.ALLOWED: 4,
}


def _stricter(a: Permission, b: Permission) -> Permission:
    return a if _ORDER[a] <= _ORDER[b] else b


def _at_class(value: Permission, kind: ActorKind, action_class: ActionClass) -> Permission:
    """02 Policy on top of the table, for the class a derived action came out at."""
    if action_class == ActionClass.HIGH:
        if kind.is_person:
            return _stricter(value, Permission.ALLOWED_WITH_PASSKEY)
        return Permission.NEVER
    if action_class == ActionClass.MEDIUM:
        if kind == ActorKind.TOKEN_AGENT:
            return _stricter(value, Permission.NEEDS_APPROVAL)
        if kind == ActorKind.CONCIERGE:
            return _stricter(value, Permission.DRAFT_ONLY)
    return value


def lookup(action_id: str) -> Action | None:
    return TABLE.get(action_id)


def decide(actor: Actor, act: Act, context: Context) -> Decision:
    """Decide one request. Every action goes through here."""
    # 1. Access, before anything else: unreadable reads as absent.
    if not context.access.may_read(actor, act.target):
        return _refuse(act, Reason.NOT_FOUND)
    action = TABLE.get(act.action_id)
    # Memory: rights follow the space, not the account role (15 section 1).
    members = act.target.space_members or frozenset()
    space_bound = action is not None and action.space_bound
    if space_bound and isinstance(actor, Person) and actor.id not in members:
        return _refuse(act, Reason.NOT_FOUND)

    # 2. The action: known, offered, switched on.
    if action is None:
        if act.action_id in NOT_OFFERED_IDS:
            return _refuse(act, Reason.NOT_OFFERED)
        return _refuse(act, Reason.UNKNOWN_ACTION)
    if isinstance(actor, Concierge) and CONCIERGE_PHASE not in context.phases:
        return _refuse(act, Reason.ACTOR_NOT_ACTIVE)
    if action.phase not in context.phases:
        return _refuse(act, Reason.NOT_IN_THIS_PHASE)

    # 3. What the table allows this actor.
    value = action.who.of(actor.kind)
    if isinstance(actor, Token) and actor.acting_for is not None:
        # A personal token: a subset of its person's rights, never a passkey act (02 Tokens).
        value = _stricter(value, action.who.of(_ROLE_KIND[actor.acting_for]))
        if value == Permission.ALLOWED_WITH_PASSKEY:
            value = Permission.NEVER
    if value == Permission.NEVER:
        return _refuse(act, Reason.NOT_PERMITTED)

    # 4. The channel.
    if action.channel == Channel.BROWSER and not (
        isinstance(actor, Person) and context.channel == Channel.BROWSER
    ):
        return _refuse(act, Reason.WRONG_CHANNEL)
    if action.channel == Channel.MACHINE and context.channel != Channel.MACHINE:
        return _refuse(act, Reason.WRONG_CHANNEL)

    # 5. The class, settled per request for a derived action.
    action_class = action.action_class
    if action_class == ActionClass.DERIVED:
        try:
            action_class = RULES[action.id](act.parameters)
        except ClassUnknownError:
            return _refuse(act, Reason.CLASS_UNKNOWN)
        except NotOfferedError:
            return _refuse(act, Reason.NOT_OFFERED)

    # 6. The scope. A token without it may still ask a person for a low act
    # (02 Policy, catalogue header): the request becomes an approval request.
    if isinstance(actor, Token) and not holds_scope(actor.scopes, action.scope):
        # Medium and high stay refused, and so does an act no approval can bind to.
        if action_class != ActionClass.LOW or action.approval_binds_to == Binding.NONE:
            return _refuse(act, Reason.SCOPE_MISSING, action_class)
        value = _stricter(value, Permission.NEEDS_APPROVAL)
    if isinstance(actor, Concierge):
        if actor.mode == ConciergeMode.OFF:
            return _refuse(act, Reason.CONCIERGE_OFF)
        if value == Permission.ALLOWED and not (
            actor.mode == ConciergeMode.AUTONOMOUS
            and action.id in actor.autonomous
            and holds_scope(actor.scopes, action.scope)
        ):
            value = Permission.DRAFT_ONLY  # it becomes a proposal

    # 02 Policy on top of the table, for the class a derived action came out at.
    if action.action_class == ActionClass.DERIVED:
        value = _at_class(value, actor.kind, action_class)
        if value == Permission.NEVER:
            return _refuse(act, Reason.TOO_HIGH_FOR_ACTOR, action_class)

    # 7. Confirmation and approval.
    if value == Permission.ALLOWED:
        return Decision(Outcome.ALLOW, act.action_id, None, action_class)
    try:
        digest = act_digest(action, act, actor.ref)
    except IncompleteActError:
        if value == Permission.DRAFT_ONLY and action.approval_binds_to == Binding.NONE:
            return Decision(Outcome.DRAFT_ONLY, act.action_id, None, action_class)
        return _refuse(act, Reason.ACT_INCOMPLETE, action_class)
    if value == Permission.ALLOWED_WITH_PASSKEY:
        if context.confirmed_digest == digest:
            return Decision(Outcome.ALLOW, act.action_id, Reason.CONFIRMED, action_class, digest)
        return Decision(Outcome.ALLOW_WITH_PASSKEY, act.action_id, None, action_class, digest)
    if value == Permission.NEEDS_APPROVAL:
        approval = context.approval
        if approval is None:
            return Decision(Outcome.NEEDS_APPROVAL, act.action_id, None, action_class, digest)
        now = context.now or datetime.now(UTC)
        if approval_holds(approval, action, act, actor.ref, action_class, now):
            return Decision(Outcome.ALLOW, act.action_id, Reason.APPROVED, action_class, digest)
        return Decision(
            Outcome.NEEDS_APPROVAL, act.action_id, Reason.APPROVAL_VOID, action_class, digest
        )
    return Decision(Outcome.DRAFT_ONLY, act.action_id, None, action_class, digest)
