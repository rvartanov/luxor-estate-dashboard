"""Permission tests generated from the policy table.

For every catalogue row and every actor there are two tests, each with its
own test id (``<action>-<actor>``):

- ``test_the_table_decides`` gives the actor everything the row asks for (its
  scope bound to the act's object, the right channel, the phase switched on,
  membership of the space, the Concierge in mode Autonomous with the action on
  its list, trusted facts at the lowest class) and expects exactly the table's
  value: allow, allow with passkey, needs approval, draft only, or a refusal
  for ``never``. Scopes the catalogue writes as prose fail closed;
- ``test_the_table_refuses`` takes away the one thing that lets the actor in
  (the scope for a token, the mode for the Concierge, the channel or the
  phase for a person; the phase for a token whose low act would otherwise
  become an approval request) and expects a refusal with the matching reason.
  A ``never`` cell stays refused even when the actor holds every scope.

Per row there are also tests that access comes first (``not_found`` for
everyone), that only phase 1 is switched on by default, and, for rows open to
a token, what a token without the scope gets.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from led.common.policy.catalogue import GRANT_SCOPES, PHASES
from led.common.policy.decide import (
    PHASE_1,
    TABLE,
    Act,
    Actor,
    ClassFacts,
    Concierge,
    ConciergeMode,
    Context,
    Decision,
    Outcome,
    Person,
    Reason,
    Role,
    Target,
    Token,
    decide,
)
from led.common.policy.derived import RULES
from led.common.policy.model import Action, ActionClass, ActorKind, Binding, Channel, Permission

ALL_PHASES = frozenset(PHASES)
OBJECT = "example"

EXPECTED = {
    Permission.ALLOWED: Outcome.ALLOW,
    Permission.ALLOWED_WITH_PASSKEY: Outcome.ALLOW_WITH_PASSKEY,
    Permission.NEEDS_APPROVAL: Outcome.NEEDS_APPROVAL,
    Permission.DRAFT_ONLY: Outcome.DRAFT_ONLY,
    Permission.NEVER: Outcome.REFUSE,
}

# Trusted facts that give each derived action its lowest class: the table's
# who values hold for that class (checked in test_policy_decide.py).
LOWEST: dict[str, dict[str, object]] = {
    "module.enable": {"module_tier": "display", "data_class": "public"},
    "module.disable": {"raises_safety_signals": False, "keeps_something_closed": False},
    "notification.disclosure.set": {
        "direction": "quieter",
        "data_class": "public",
        "house_domain": False,
    },
    "audit.retention.set": {"direction": "longer"},
    "register.suggestion.accept": {"starts_probes_or_routing": False},
    "measurement.retention.set": {"direction": "longer"},
    "approval.grant": {"approved_class": "low"},
    "job.run_now": {"declared": True, "steps": "own_results"},
    "route.rollback": {"restores_public": False},
    "route.recover": {"restores_public": False},
    "mcp_server.access.set": {"adds_users": False},
    "pipeline.rerun": {"declared": True, "steps": "own_results"},
    "log.redaction.set": {"direction": "more"},
    "memory.curation.decide": {"accepts": "fact"},
    "memory.undo_window.set": {"direction": "longer"},
    "memory.collection.sensitivity.set": {"direction": "stricter"},
    "memory.collection.retention.set": {"direction": "longer"},
    "house.reading.set": {"direction": "less", "drops_safety_source": False},
    "house.room.presence.set": {"presence": "hidden"},
    "house.device.set": {"expanded_effects": ["sets_device"], "confirmed_comfort": True},
    "house.automation.switch": {"switch": "on", "effects_when_on": ["sets_device"]},
    "house.scene.activate": {"expanded_effects": ["sets_device"]},
}

# Everything any binding can need, so that no cell fails for a missing part.
SHOWN = {
    "preview_digest": "0" * 64,
    "task": {"request": "example task", "assignee": "agent-example"},
    "grant": {"holder": "agent-example", "scopes": ["example"]},
    "forget_scope": {"item": "record-example", "copies": 0},
    "request_digest": "1" * 64,
}


def _concrete(scope: str | None) -> frozenset[str]:
    """The scope a token holds to cover ``scope`` for an act on OBJECT."""
    if scope is None or scope in GRANT_SCOPES:
        return frozenset()
    return frozenset({scope.replace("<source>", OBJECT)})


EVERY_SCOPE = frozenset(s for a in TABLE.values() for s in _concrete(a.scope))


class Access:
    def __init__(self, readable: bool) -> None:
        self.readable = readable

    def may_read(self, actor: Actor, target: Target) -> bool:
        return self.readable


class Facts:
    """The trusted side, faked: the lowest-class facts of each derived action."""

    def facts_for(self, action: Action, act: Act) -> ClassFacts | None:
        values = LOWEST.get(action.id)
        return ClassFacts(values) if values is not None else None


def _actor(action: Action, kind: ActorKind, scopes: frozenset[str] | None = None) -> Actor:
    if kind.is_person:
        return Person("person-example", Role(kind.value.removeprefix("person_")))
    held = _concrete(action.scope) if scopes is None else scopes
    if kind == ActorKind.TOKEN_AGENT:
        return Token("token-example", held)
    return Concierge("concierge-example", held, ConciergeMode.AUTONOMOUS, frozenset({action.id}))


def _act(action: Action, actor: Actor) -> Act:
    members = frozenset({actor.ref}) if action.space_bound else None
    return Act(
        action.id,
        Target("example", "example-1", members),
        revision="r1",
        shown=SHOWN,
        scope_objects={"source": OBJECT},
    )


def _context(action: Action, kind: ActorKind, **changes: object) -> Context:
    channel = action.channel or (Channel.BROWSER if kind.is_person else Channel.API)
    context = Context(access=Access(True), channel=channel, phases=ALL_PHASES, facts=Facts())
    return replace(context, **changes)  # type: ignore[arg-type]


def _decide(action: Action, kind: ActorKind, actor: Actor | None = None, **changes: object):  # type: ignore[no-untyped-def]
    actor = actor or _actor(action, kind)
    return decide(actor, _act(action, actor), _context(action, kind, **changes))


def _prose_scope(action: Action) -> bool:
    return action.scope in GRANT_SCOPES


def _expected(action: Action, kind: ActorKind) -> tuple[Outcome, Reason | None]:
    value = action.who.of(kind)
    if value != Permission.NEVER and _prose_scope(action):
        if kind == ActorKind.TOKEN_AGENT:
            return Outcome.REFUSE, Reason.SCOPE_MISSING  # fails closed until it has a name
        if kind == ActorKind.CONCIERGE and value == Permission.ALLOWED:
            return Outcome.DRAFT_ONLY, None  # it cannot act itself, so it proposes
    if value == Permission.NEVER:
        return Outcome.REFUSE, Reason.NOT_PERMITTED
    return EXPECTED[value], None


CELLS = [
    pytest.param(action, kind, id=f"{action.id}-{kind.value}")
    for action in TABLE.values()
    for kind in ActorKind
]
ROWS = [pytest.param(action, id=action.id) for action in TABLE.values()]


@pytest.mark.parametrize(("action", "kind"), CELLS)
def test_the_table_decides(action: Action, kind: ActorKind) -> None:
    decision = _decide(action, kind)
    outcome, reason = _expected(action, kind)
    assert decision.outcome == outcome, decision
    if outcome == Outcome.REFUSE:
        assert decision.reason == reason
    if outcome in (Outcome.ALLOW_WITH_PASSKEY, Outcome.NEEDS_APPROVAL):
        assert decision.digest is not None
        assert len(decision.digest) == 64


def _asks_without_scope(action: Action) -> bool:
    """A token without the scope may ask for a low act that an approval can bind to."""
    lowest = action.action_class
    if lowest == ActionClass.DERIVED:
        lowest = RULES[action.id](LOWEST[action.id])
    return (
        lowest == ActionClass.LOW
        and action.approval_binds_to != Binding.NONE
        and action.scope is not None
        and not _prose_scope(action)
    )


TOKEN_ROWS = [
    pytest.param(action, id=action.id)
    for action in TABLE.values()
    if action.who.token_agent != Permission.NEVER
]


@pytest.mark.parametrize("action", TOKEN_ROWS)
def test_a_token_without_the_scope(action: Action) -> None:
    """Low becomes an approval request; medium, high, unbindable and prose scopes are refused."""
    others = EVERY_SCOPE - _concrete(action.scope)
    actor = _actor(action, ActorKind.TOKEN_AGENT, others)
    decision = _decide(action, ActorKind.TOKEN_AGENT, actor)
    if _asks_without_scope(action):
        assert decision.outcome == Outcome.NEEDS_APPROVAL, decision
        assert decision.digest is not None
    else:
        assert decision.outcome == Outcome.REFUSE, decision
        assert decision.reason == Reason.SCOPE_MISSING


def _refusal(action: Action, kind: ActorKind) -> tuple[Decision, Reason]:
    if action.who.of(kind) == Permission.NEVER:
        everything = EVERY_SCOPE | _concrete(action.scope)
        return _decide(action, kind, _actor(action, kind, everything)), Reason.NOT_PERMITTED
    if kind == ActorKind.TOKEN_AGENT and not _asks_without_scope(action):
        others = EVERY_SCOPE - _concrete(action.scope)
        return _decide(action, kind, _actor(action, kind, others)), Reason.SCOPE_MISSING
    if kind == ActorKind.CONCIERGE:
        off = Concierge("concierge-example", _concrete(action.scope), ConciergeMode.OFF)
        return _decide(action, kind, off), Reason.CONCIERGE_OFF
    if kind.is_person and action.channel is not None:
        return _decide(action, kind, channel=Channel.API), Reason.WRONG_CHANNEL
    return _decide(action, kind, phases=ALL_PHASES - {action.phase}), Reason.NOT_IN_THIS_PHASE


@pytest.mark.parametrize(("action", "kind"), CELLS)
def test_the_table_refuses(action: Action, kind: ActorKind) -> None:
    decision, reason = _refusal(action, kind)
    assert decision.outcome == Outcome.REFUSE, decision
    assert decision.reason == reason


@pytest.mark.parametrize("action", ROWS)
def test_access_comes_first(action: Action) -> None:
    """An unreadable target is refused like a missing one, for every actor."""
    for kind in ActorKind:
        actor = _actor(action, kind)
        act = _act(action, actor)
        context = _context(action, kind, access=Access(False))
        hidden = decide(actor, act, context)
        missing = decide(actor, replace(act, target=Target("example", "does-not-exist")), context)
        assert hidden == missing == Decision(Outcome.REFUSE, action.id, Reason.NOT_FOUND)


@pytest.mark.parametrize("action", ROWS)
def test_only_phase_1_is_switched_on(action: Action) -> None:
    for kind in ActorKind:
        decision = _decide(action, kind, phases=PHASE_1)
        if kind == ActorKind.CONCIERGE:
            assert decision.reason == Reason.ACTOR_NOT_ACTIVE, "the Concierge waits for phase 4"
        elif action.phase != "1":
            assert decision.reason == Reason.NOT_IN_THIS_PHASE
        else:
            assert decision.outcome == _expected(action, kind)[0]
