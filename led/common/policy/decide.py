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

The order of the checks is fixed. The actor must be one LED knows. Then
**access**: an actor that may not read the target, or that is not a member of
the Memory space the target lives in, gets ``not_found``, the same answer as
for a target that does not exist, before anything about the action is looked
at. Then the action itself (known, offered, switched on in this phase), the
actor (active, and what the table allows it), the channel, the class of a
derived action, the scope, and last the confirmation or approval.

The policy never trusts text (principle 4): only the actor object, built by
the gateway from a signed-in session or a checked token, carries rights; the
class of a derived action comes from trusted facts (:class:`FactSource`),
never from the request's parameters.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol

from led.common.i18n import translate
from led.common.policy.approvals import ApprovalLedger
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

DIGEST_FORMAT = "led-act-2"
_WILDCARD = ("*", "<", ">")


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


def _check_scopes(scopes: frozenset[str]) -> None:
    for scope in scopes:
        if not isinstance(scope, str) or any(w in scope for w in _WILDCARD):
            raise ValueError(f"a held scope is one exact name, never a wildcard: {scope!r}")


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
    person's role (``acting_for``). Scopes are exact names: 02 has no wildcard.
    """

    id: str
    scopes: frozenset[str]
    token_kind: TokenKind = TokenKind.AGENT
    acting_for: Role | None = None

    def __post_init__(self) -> None:
        _check_scopes(self.scopes)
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

    def __post_init__(self) -> None:
        _check_scopes(self.scopes)

    @property
    def kind(self) -> ActorKind:
        return ActorKind.CONCIERGE

    @property
    def ref(self) -> str:
        return f"concierge:{self.token_id}"


Actor = Person | Token | Concierge


def actor_kind(actor: object) -> ActorKind | None:
    """The table column of an actor, or None for anything LED does not know."""
    kind = type(actor)
    if kind is Person:
        role = getattr(actor, "role", None)
        return _ROLE_KIND.get(role) if isinstance(role, Role) else None
    if kind is Token:
        return ActorKind.TOKEN_AGENT
    if kind is Concierge:
        return ActorKind.CONCIERGE
    return None


# -- the act ------------------------------------------------------------------


def _check_json(value: object, where: str) -> None:
    """Plain JSON with text keys only, so the digest is well defined."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"{where}: keys must be text, not {key!r}")
            _check_json(item, f"{where}.{key}")
    elif isinstance(value, list | tuple):
        for item in value:
            _check_json(item, where)
    elif not (value is None or isinstance(value, str | int | float | bool)):
        raise ValueError(f"{where}: {type(value).__name__} is not plain JSON")


@dataclass(frozen=True)
class Target:
    """What the act is about.

    ``space_members`` is set for a thing in a Memory space: the refs
    (``person:…``, ``token:…``, ``concierge:…``) of the actors who may see it.
    """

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

    ``parameters`` are what the act sets or starts. They are bound into every
    digest but never decide a class. ``scope_objects`` name the objects the
    action's scope placeholders stand for (``{"source": "backup-job"}`` for
    ``signals:raise:<source>``). ``shown`` holds what a person is shown
    besides the parameters and what the binding needs: ``preview_digest``
    (act_preview), ``task``, ``grant``, ``forget_scope`` or ``request_digest``
    (approved_request).
    """

    action_id: str
    target: Target
    parameters: Mapping[str, object] = field(default_factory=dict)
    revision: str | None = None
    expires_at: str | None = None
    shown: Mapping[str, object] = field(default_factory=dict)
    scope_objects: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.action_id or len(self.action_id) > 128:
            raise ValueError("an action id is 1 to 128 characters")
        _check_json(self.parameters, "parameters")
        _check_json(self.shown, "shown")
        for name, value in self.scope_objects.items():
            if not isinstance(value, str) or not value or ":" in value:
                raise ValueError(f"scope object {name!r} must be one plain name")
            if any(w in value for w in _WILDCARD):
                raise ValueError(f"scope object {name!r} must not be a wildcard")


# -- trusted facts for derived classes -------------------------------------------


@dataclass(frozen=True)
class ClassFacts:
    """Facts that settle the class of a derived action, from LED's trusted side.

    What was declared at registration, a module's tier and data class, the
    effects the executor expanded, the direction worked out from the stored
    current value. Never anything the requester wrote.
    """

    values: Mapping[str, object]

    def __post_init__(self) -> None:
        _check_json(self.values, "facts")


class FactSource(Protocol):
    """The trusted side that knows the facts of an act (the register, from piece 3)."""

    def facts_for(self, action: Action, act: Act) -> ClassFacts | None: ...


# What each binding needs beyond the act itself, and where it is read from.
BINDING_NEEDS: Mapping[Binding, tuple[str, str] | None] = {
    Binding.ACT: None,
    Binding.ACT_PREVIEW: ("shown", "preview_digest"),
    Binding.EFFECTS_EXPANDED: ("facts", ""),  # the expanded effects the class came from
    Binding.TASK: ("shown", "task"),
    Binding.GRANT: ("shown", "grant"),
    Binding.FORGET_SCOPE: ("shown", "forget_scope"),
    Binding.APPROVED_REQUEST: ("shown", "request_digest"),
}


class IncompleteActError(ValueError):
    """The act lacks what its binding covers, so nothing can be bound to it."""


def act_digest(action: Action, act: Act, requester: str, facts: ClassFacts | None = None) -> str:
    """The digest a passkey confirmation or an approval binds to.

    It covers the action, the target, every parameter, the object revision,
    the requester, the expiry, what was shown, the scope objects and the
    trusted facts the class was settled from (for a scene: the whole expanded
    set of effects). Any change gives another digest, which voids an approval
    given for the old one.
    """
    binding = action.approval_binds_to
    if binding == Binding.NONE:
        raise IncompleteActError(f"{action.id} binds to nothing")
    need = BINDING_NEEDS[binding]
    if need is not None:
        where, key = need
        if where == "facts":
            missing = facts is None or not facts.values
        else:
            missing = act.shown.get(key) in (None, "", [], {})
        if missing:
            raise IncompleteActError(f"{action.id} binds to {binding}: {where}.{key} is missing")
    try:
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
                "scope_objects": dict(act.scope_objects),
                "facts": dict(facts.values) if facts else None,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise IncompleteActError(f"{action.id}: the act is not plain JSON") from exc
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# -- the context and the decision -----------------------------------------


class ReadAccess(Protocol):
    """Answers whether an actor may read a target. Unknown targets read as False."""

    def may_read(self, actor: Actor, target: Target) -> bool: ...


@dataclass(frozen=True)
class Context:
    """Everything around a request that is not the actor or the act.

    ``channel`` is where the request came in; ``browser`` means a signed-in
    browser session (02). ``confirmed_digest`` is set only by the executor
    after it verified a fresh passkey signature over that digest (02 Fresh
    confirmation). ``facts`` is the trusted source of class facts; ``ledger``
    records which approvals were used.
    """

    access: ReadAccess
    channel: Channel
    phases: frozenset[str] = PHASE_1
    approval: Approval | None = None
    confirmed_digest: str | None = None
    facts: FactSource | None = None
    ledger: ApprovalLedger | None = None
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
    UNKNOWN_ACTOR = "unknown_actor"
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
    APPROVAL_USED = "approval_used"
    SELF_APPROVAL = "self_approval"
    PASSKEY_NEEDED = "passkey_needed"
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
    approval_request_id: str | None = None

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


# -- approvals ----------------------------------------------------------------------

_SEAL = object()


@dataclass(frozen=True)
class ApprovalRequest:
    """A request waiting for a person, made from a ``needs_approval`` decision."""

    request_id: str
    action_id: str
    digest: str
    requester: str
    action_class: ActionClass


def request_approval(decision: Decision, requester: Actor, request_id: str) -> ApprovalRequest:
    """Turn a ``needs_approval`` decision into a request a person can approve."""
    if decision.outcome != Outcome.NEEDS_APPROVAL or decision.digest is None:
        raise ValueError("only a needs_approval decision with a digest becomes a request")
    if decision.action_class is None or not request_id:
        raise ValueError("a request needs a class and an id")
    return ApprovalRequest(
        request_id, decision.action_id, decision.digest, requester.ref, decision.action_class
    )


class Approval:
    """A person's approval of one request, bound to the digest of the act.

    It exists only through :func:`grant_approval`: constructing one any other
    way fails. It holds for the exact act it was given for, once, until it
    expires. When anything in the act or its facts changes, the digest differs
    and the approval is void.
    """

    __slots__ = ("action_id", "approved_by", "digest", "expires_at", "request_id", "requester")

    request_id: str
    action_id: str
    digest: str
    requester: str
    approved_by: str
    expires_at: datetime

    def __init__(
        self,
        seal: object,
        request: ApprovalRequest,
        approved_by: str,
        expires_at: datetime,
    ) -> None:
        if seal is not _SEAL:
            raise TypeError("an Approval is made only by grant_approval")
        for name, value in (
            ("request_id", request.request_id),
            ("action_id", request.action_id),
            ("digest", request.digest),
            ("requester", request.requester),
            ("approved_by", approved_by),
            ("expires_at", expires_at),
        ):
            object.__setattr__(self, name, value)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("an Approval cannot be changed")

    def __repr__(self) -> str:
        return f"Approval({self.request_id!r}, {self.action_id!r}, by {self.approved_by!r})"


class ApprovalRefusedError(PermissionError):
    """The grant was refused. ``reason`` says why."""

    def __init__(self, reason: Reason) -> None:
        super().__init__(reason.value)
        self.reason = reason


@dataclass(frozen=True)
class _ApprovedClass:
    action_class: ActionClass

    def facts_for(self, action: Action, act: Act) -> ClassFacts | None:
        return ClassFacts({"approved_class": self.action_class.value})


def grant_approval(
    approver: Actor,
    approver_context: Context,
    request: ApprovalRequest,
    expires_at: datetime,
) -> Approval:
    """The one way to make an :class:`Approval`.

    The approver is a person, never a token or the Concierge and never the
    requester, in a signed-in browser session, and the act ``approval.grant``
    must be allowed for them by the policy itself, which means the owner role
    and a fresh passkey confirmation of that grant (``confirmed_digest``).
    """
    if actor_kind(approver) is None or type(approver) is not Person:
        raise ApprovalRefusedError(Reason.NOT_PERMITTED)
    if approver.ref == request.requester:
        raise ApprovalRefusedError(Reason.SELF_APPROVAL)
    if approver_context.channel != Channel.BROWSER:
        raise ApprovalRefusedError(Reason.WRONG_CHANNEL)
    grant = grant_act(request)
    context = replace(approver_context, facts=_ApprovedClass(request.action_class), approval=None)
    decision = decide(approver, grant, context)
    if decision.outcome == Outcome.ALLOW_WITH_PASSKEY:
        raise ApprovalRefusedError(Reason.PASSKEY_NEEDED)
    if decision.outcome != Outcome.ALLOW:
        raise ApprovalRefusedError(decision.reason or Reason.NOT_PERMITTED)
    return Approval(_SEAL, request, approver.ref, expires_at)


def grant_act(request: ApprovalRequest) -> Act:
    """The act ``approval.grant`` for one request: what the approver confirms."""
    return Act(
        "approval.grant",
        Target("approval", request.request_id),
        shown={"request_digest": request.digest},
    )


def grant_digest(approver: Person, approver_context: Context, request: ApprovalRequest) -> str:
    """The digest the approver's passkey confirmation of the grant must sign."""
    context = replace(approver_context, facts=_ApprovedClass(request.action_class), approval=None)
    decision = decide(approver, grant_act(request), context)
    if decision.digest is None:
        raise ApprovalRefusedError(decision.reason or Reason.NOT_PERMITTED)
    return decision.digest


def approval_holds(
    approval: Approval, act: Act, requester: str, digest: str, now: datetime
) -> bool:
    """Whether an approval covers this act as it is now, compared again at run time."""
    return (
        isinstance(approval, Approval)
        and approval.action_id == act.action_id
        and approval.requester == requester
        and approval.digest == digest
        and now < approval.expires_at
    )


# -- scopes ---------------------------------------------------------------------


def resolve_scope(needed: str | None, act: Act) -> str | None:
    """The exact scope this act needs, with its placeholders bound to the act.

    ``signals:raise:<source>`` for an act on source ``backup-job`` needs
    exactly ``signals:raise:backup-job``. A placeholder the act does not name,
    and every scope the catalogue writes as prose (the vault and Memory
    grants), resolve to None: nothing covers them until they have machine
    names.
    """
    if needed is None or needed in GRANT_SCOPES:
        return None
    parts = []
    for part in needed.split(":"):
        if part.startswith("<") and part.endswith(">"):
            value = act.scope_objects.get(part[1:-1])
            if not value:
                return None
            parts.append(value)
        else:
            parts.append(part)
    return ":".join(parts)


def holds_scope(scopes: frozenset[str], needed: str | None, act: Act) -> bool:
    resolved = resolve_scope(needed, act)
    return resolved is not None and resolved in scopes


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


def decide(actor: Actor, act: Act, context: Context) -> Decision:
    """Decide one request. Every action goes through here."""
    # 0. Only actors LED knows, with a role it knows.
    kind = actor_kind(actor)
    if kind is None:
        return _refuse(act, Reason.UNKNOWN_ACTOR)

    # 1. Access, before anything else: unreadable reads as absent. So does a
    # thing in a Memory space the actor is not a member of (15 section 1).
    if not context.access.may_read(actor, act.target):
        return _refuse(act, Reason.NOT_FOUND)
    members = act.target.space_members
    if members is not None and actor.ref not in members:
        return _refuse(act, Reason.NOT_FOUND)
    action = TABLE.get(act.action_id)
    if action is not None and action.space_bound and members is None:
        return _refuse(act, Reason.NOT_FOUND)  # a Memory act names a thing in a space

    # 2. The action: known, offered, switched on.
    if action is None:
        if act.action_id in NOT_OFFERED_IDS:
            return _refuse(act, Reason.NOT_OFFERED)
        return _refuse(act, Reason.UNKNOWN_ACTION)
    if kind == ActorKind.CONCIERGE and CONCIERGE_PHASE not in context.phases:
        return _refuse(act, Reason.ACTOR_NOT_ACTIVE)
    if action.phase not in context.phases:
        return _refuse(act, Reason.NOT_IN_THIS_PHASE)

    # 3. What the table allows this actor.
    value = action.who.of(kind)
    if isinstance(actor, Token) and actor.acting_for is not None:
        # A personal token: a subset of its person's rights, never a passkey act (02 Tokens).
        person_kind = _ROLE_KIND.get(actor.acting_for)
        if person_kind is None:
            return _refuse(act, Reason.UNKNOWN_ACTOR)
        value = _stricter(value, action.who.of(person_kind))
        if value == Permission.ALLOWED_WITH_PASSKEY:
            value = Permission.NEVER
    if value == Permission.NEVER:
        return _refuse(act, Reason.NOT_PERMITTED)

    # 4. The channel.
    if action.channel == Channel.BROWSER and not (
        kind.is_person and context.channel == Channel.BROWSER
    ):
        return _refuse(act, Reason.WRONG_CHANNEL)
    if action.channel == Channel.MACHINE and context.channel != Channel.MACHINE:
        return _refuse(act, Reason.WRONG_CHANNEL)

    # 5. The class. A derived action is settled from trusted facts only.
    action_class = action.action_class
    facts: ClassFacts | None = None
    if action_class == ActionClass.DERIVED:
        facts = context.facts.facts_for(action, act) if context.facts else None
        if facts is None:
            return _refuse(act, Reason.CLASS_UNKNOWN)
        try:
            action_class = RULES[action.id](facts.values)
        except ClassUnknownError:
            return _refuse(act, Reason.CLASS_UNKNOWN)
        except NotOfferedError:
            return _refuse(act, Reason.NOT_OFFERED)

    # 6. The scope, bound to this act's objects. A token without it may still
    # ask a person for a low act (02 Policy, catalogue header).
    if isinstance(actor, Token) and not holds_scope(actor.scopes, action.scope, act):
        fails_closed = action.scope is None or action.scope in GRANT_SCOPES
        bindable = action.approval_binds_to != Binding.NONE
        if fails_closed or action_class != ActionClass.LOW or not bindable:
            return _refuse(act, Reason.SCOPE_MISSING, action_class)
        value = _stricter(value, Permission.NEEDS_APPROVAL)
    if isinstance(actor, Concierge):
        if actor.mode == ConciergeMode.OFF:
            return _refuse(act, Reason.CONCIERGE_OFF)
        if value == Permission.ALLOWED and not (
            actor.mode == ConciergeMode.AUTONOMOUS
            and action.id in actor.autonomous
            and holds_scope(actor.scopes, action.scope, act)
        ):
            value = Permission.DRAFT_ONLY  # it becomes a proposal

    # 02 Policy on top of the table, for the class a derived action came out at.
    if action.action_class == ActionClass.DERIVED:
        value = _at_class(value, kind, action_class)
        if value == Permission.NEVER:
            return _refuse(act, Reason.TOO_HIGH_FOR_ACTOR, action_class)

    # 7. Confirmation and approval.
    if value == Permission.ALLOWED:
        return Decision(Outcome.ALLOW, act.action_id, None, action_class)
    try:
        digest = act_digest(action, act, actor.ref, facts)
    except IncompleteActError:
        if value == Permission.DRAFT_ONLY and action.approval_binds_to == Binding.NONE:
            return Decision(Outcome.DRAFT_ONLY, act.action_id, None, action_class)
        return _refuse(act, Reason.ACT_INCOMPLETE, action_class)
    if value == Permission.ALLOWED_WITH_PASSKEY:
        if context.confirmed_digest == digest:
            return Decision(Outcome.ALLOW, act.action_id, Reason.CONFIRMED, action_class, digest)
        return Decision(Outcome.ALLOW_WITH_PASSKEY, act.action_id, None, action_class, digest)
    if value == Permission.NEEDS_APPROVAL:
        return _with_approval(act, actor, context, action_class, digest)
    return Decision(Outcome.DRAFT_ONLY, act.action_id, None, action_class, digest)


def _with_approval(
    act: Act, actor: Actor, context: Context, action_class: ActionClass, digest: str
) -> Decision:
    approval = context.approval
    if approval is None:
        return Decision(Outcome.NEEDS_APPROVAL, act.action_id, None, action_class, digest)
    now = context.now or datetime.now(UTC)
    if context.ledger is None or not approval_holds(approval, act, actor.ref, digest, now):
        return Decision(
            Outcome.NEEDS_APPROVAL, act.action_id, Reason.APPROVAL_VOID, action_class, digest
        )
    if context.ledger.is_used(approval.request_id):
        return _refuse(act, Reason.APPROVAL_USED, action_class)
    return Decision(
        Outcome.ALLOW, act.action_id, Reason.APPROVED, action_class, digest, approval.request_id
    )
