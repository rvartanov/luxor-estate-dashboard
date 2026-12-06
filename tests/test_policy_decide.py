"""The policy function: order of checks, actors, scopes, phases, trusted facts and texts."""

from __future__ import annotations

from dataclasses import dataclass, replace

import pytest

from led.common import i18n
from led.common.policy import decide as decide_module
from led.common.policy.catalogue import PHASES
from led.common.policy.decide import (
    PHASE_1,
    TABLE,
    Act,
    Actor,
    ClassFacts,
    Concierge,
    ConciergeMode,
    Context,
    Outcome,
    Person,
    Reason,
    Role,
    Target,
    Token,
    TokenKind,
    act_digest,
    decide,
    resolve_scope,
)
from led.common.policy.model import Action, ActionClass, Channel, Permission

LOW, MEDIUM, HIGH = ActionClass.LOW, ActionClass.MEDIUM, ActionClass.HIGH
ALL = frozenset(PHASES)

OWNER = Person("owner-example", Role.OWNER)
OPERATOR = Person("operator-example", Role.OPERATOR)
VIEWER = Person("viewer-example", Role.VIEWER)


class Access:
    """Reads only the targets it was given."""

    def __init__(self, *readable: str) -> None:
        self.readable = set(readable)

    def may_read(self, actor: Actor, target: Target) -> bool:
        return target.id in self.readable


@dataclass
class Facts:
    """The trusted side, faked: fixed facts per action id."""

    by_action: dict[str, dict[str, object]]

    def facts_for(self, action: Action, act: Act) -> ClassFacts | None:
        values = self.by_action.get(action.id)
        return ClassFacts(values) if values is not None else None


THING = Target("thing", "example-host")
READ_ALL = Access(THING.id, "estate", "scene-1", "space-1", "job-1", "module-1")


def ctx(channel: Channel = Channel.BROWSER, **changes: object) -> Context:
    base = Context(access=READ_ALL, channel=channel, phases=ALL, facts=Facts({}))
    return replace(base, **changes)  # type: ignore[arg-type]


def facts(**by_action: dict[str, object]) -> Facts:
    return Facts({k.replace("__", "."): v for k, v in by_action.items()})


def act(action_id: str, target: Target = THING, **parameters: object) -> Act:
    return Act(action_id, target, parameters=parameters, revision="r1")


# -- the order of the checks ------------------------------------------------------


def test_access_is_checked_before_the_action_is_looked_at() -> None:
    hidden = Target("thing", "someone-elses")
    for action_id in ("thing.register", "no.such.action", "script.run", "estate.rename"):
        decision = decide(VIEWER, act(action_id, hidden), ctx(phases=frozenset()))
        assert decision.outcome == Outcome.REFUSE
        assert decision.reason == Reason.NOT_FOUND


@pytest.mark.parametrize(
    "actor",
    [
        OWNER,
        Token("token-example", frozenset({"actions:run:note.add"})),
        Concierge("concierge-example", frozenset(), ConciergeMode.AUTONOMOUS),
    ],
    ids=["person", "token", "concierge"],
)
@pytest.mark.parametrize("action_id", ["memory.space.open", "note.add", "no.such.action"])
def test_a_thing_in_a_space_reads_as_absent_for_every_non_member(
    actor: Actor, action_id: str
) -> None:
    """15 section 1: per target, before the action is even looked up."""
    space = Target("space", "space-1", space_members=frozenset({"person:someone-else"}))
    assert decide(actor, act(action_id, space), ctx()).reason == Reason.NOT_FOUND


def test_a_member_of_the_space_gets_the_table() -> None:
    space = Target("space", "space-1", space_members=frozenset({OWNER.ref}))
    assert decide(OWNER, act("memory.space.open", space), ctx()).outcome != Outcome.REFUSE
    outside = Target("space", "space-1")
    assert decide(OWNER, act("memory.space.open", outside), ctx()).reason == Reason.NOT_FOUND


def test_unknown_and_not_offered_actions_are_refused() -> None:
    assert decide(OWNER, act("no.such.action"), ctx()).reason == Reason.UNKNOWN_ACTION
    assert decide(OWNER, act("script.run"), ctx()).reason == Reason.NOT_OFFERED
    assert decide(OWNER, act("command.run"), ctx()).reason == Reason.NOT_OFFERED


# -- actors -------------------------------------------------------------------------


@dataclass(frozen=True)
class LookalikePerson:
    id: str
    role: Role

    @property
    def ref(self) -> str:
        return f"person:{self.id}"


def test_only_the_three_actor_types_are_accepted() -> None:
    fake = LookalikePerson("owner-example", Role.OWNER)
    decision = decide(fake, act("estate.rename"), ctx())  # type: ignore[arg-type]
    assert decision.reason == Reason.UNKNOWN_ACTOR


def test_an_unknown_role_is_a_refusal_not_an_error() -> None:
    stranger = Person("someone", "admin")  # type: ignore[arg-type]
    assert decide(stranger, act("estate.rename"), ctx()).reason == Reason.UNKNOWN_ACTOR


# -- phases -------------------------------------------------------------------------


def test_phase_1_switches_on_only_phase_1() -> None:
    assert frozenset({"1"}) == PHASE_1
    assert Context(access=READ_ALL, channel=Channel.BROWSER).phases == PHASE_1
    later = act("notification.rules.set")
    assert TABLE["notification.rules.set"].phase == "2"
    assert decide(OWNER, later, ctx(phases=PHASE_1)).reason == Reason.NOT_IN_THIS_PHASE
    assert decide(OWNER, later, ctx(phases=PHASE_1 | {"2"})).outcome == Outcome.ALLOW


def test_the_concierge_is_not_an_actor_before_phase_4() -> None:
    concierge = Concierge(
        "concierge-example",
        frozenset({"actions:run:thing.register"}),
        ConciergeMode.AUTONOMOUS,
        frozenset({"thing.register"}),
    )
    early = decide(concierge, act("thing.register"), ctx(Channel.API, phases=PHASE_1))
    assert early.reason == Reason.ACTOR_NOT_ACTIVE
    later = decide(concierge, act("thing.register"), ctx(Channel.API, phases=PHASE_1 | {"4"}))
    assert later.outcome == Outcome.ALLOW


@pytest.mark.parametrize(
    ("mode", "listed", "expected"),
    [
        (ConciergeMode.OFF, True, Outcome.REFUSE),
        (ConciergeMode.PROPOSE, True, Outcome.DRAFT_ONLY),
        (ConciergeMode.AUTONOMOUS, False, Outcome.DRAFT_ONLY),
        (ConciergeMode.AUTONOMOUS, True, Outcome.ALLOW),
    ],
)
def test_the_concierge_acts_only_in_autonomous_mode_on_its_list(
    mode: ConciergeMode, listed: bool, expected: Outcome
) -> None:
    concierge = Concierge(
        "concierge-example",
        frozenset({"actions:run:label.apply"}),
        mode,
        frozenset({"label.apply"}) if listed else frozenset(),
    )
    assert decide(concierge, act("label.apply"), ctx(Channel.API)).outcome == expected


def test_the_concierge_without_the_scope_only_proposes() -> None:
    concierge = Concierge(
        "concierge-example", frozenset(), ConciergeMode.AUTONOMOUS, frozenset({"label.apply"})
    )
    assert decide(concierge, act("label.apply"), ctx(Channel.API)).outcome == Outcome.DRAFT_ONLY


# -- tokens and scopes ----------------------------------------------------------------


def test_a_token_without_the_action_scope_asks_for_a_low_act() -> None:
    """02 Policy: low by scope, else approval; medium and high stay refused."""
    right = Token("token-example", frozenset({"actions:run:thing.register"}))
    wrong = Token("token-example", frozenset({"actions:run:thing.label", "estate:read"}))
    assert decide(right, act("thing.register"), ctx(Channel.API)).outcome == Outcome.ALLOW
    assert decide(wrong, act("thing.register"), ctx(Channel.API)).outcome == (
        Outcome.NEEDS_APPROVAL
    )
    assert TABLE["thing.retire"].action_class == MEDIUM
    assert decide(wrong, act("thing.retire"), ctx(Channel.API)).reason == Reason.SCOPE_MISSING


def test_a_token_without_the_scope_is_refused_when_nothing_can_bind() -> None:
    """signal.acknowledge binds to nothing, so it cannot become an approval request."""
    assert TABLE["signal.acknowledge"].action_class == LOW
    token = Token("token-example", frozenset({"estate:read"}))
    decision = decide(token, act("signal.acknowledge"), ctx(Channel.API))
    assert decision.reason == Reason.SCOPE_MISSING


def test_a_placeholder_is_bound_to_the_object_of_the_act() -> None:
    """signals:raise:<source> means the source this act is about, nothing else."""
    token = Token("token-example", frozenset({"signals:raise:backup-job"}))
    own = Act("signal.raise", THING, scope_objects={"source": "backup-job"})
    other = Act("signal.raise", THING, scope_objects={"source": "web-check"})
    unnamed = Act("signal.raise", THING)
    assert decide(token, own, ctx(Channel.API, phases=ALL)).outcome == Outcome.ALLOW
    assert decide(token, other, ctx(Channel.API)).reason == Reason.SCOPE_MISSING
    assert decide(token, unnamed, ctx(Channel.API)).reason == Reason.SCOPE_MISSING
    assert resolve_scope("signals:raise:<source>", own) == "signals:raise:backup-job"
    assert resolve_scope("signals:raise:<source>", unnamed) is None


@pytest.mark.parametrize(
    "scope", ["actions:run:*", "signals:raise:<source>", "*", "estate:observe:>"]
)
def test_a_wildcard_scope_is_refused(scope: str) -> None:
    with pytest.raises(ValueError, match="wildcard"):
        Token("token-example", frozenset({scope}))
    with pytest.raises(ValueError, match="wildcard"):
        Concierge("concierge-example", frozenset({scope}))


def test_a_wildcard_scope_object_is_refused() -> None:
    with pytest.raises(ValueError, match="wildcard"):
        Act("signal.raise", THING, scope_objects={"source": "*"})
    with pytest.raises(ValueError, match="plain name"):
        Act("signal.raise", THING, scope_objects={"source": "a:b"})


@pytest.mark.parametrize(
    "action_id", ["vault.token.delegate", "vault.entry.put", "vault.consumer.use"]
)
def test_a_prose_grant_scope_never_matches(action_id: str) -> None:
    """Fails closed until the vault design names the grant; also with the same text."""
    scope = TABLE[action_id].scope
    assert scope is not None
    assert resolve_scope(scope, act(action_id)) is None
    token = Token("token-example", frozenset({"estate:read"}))
    assert decide(token, act(action_id), ctx(Channel.API)).reason == Reason.SCOPE_MISSING


def test_a_personal_token_never_has_more_than_its_person() -> None:
    scopes = frozenset({"actions:run:thing.register"})
    for_viewer = Token("token-example", scopes, TokenKind.PERSONAL, acting_for=Role.VIEWER)
    for_operator = Token("token-example", scopes, TokenKind.PERSONAL, acting_for=Role.OPERATOR)
    assert decide(for_viewer, act("thing.register"), ctx(Channel.API)).reason == (
        Reason.NOT_PERMITTED
    )
    assert decide(for_operator, act("thing.register"), ctx(Channel.API)).outcome == Outcome.ALLOW
    with pytest.raises(ValueError, match="acting_for"):
        Token("token-example", scopes, TokenKind.AGENT, acting_for=Role.OWNER)
    with pytest.raises(ValueError, match="acting_for"):
        Token("token-example", scopes, TokenKind.PERSONAL)


def test_a_personal_token_never_does_what_needs_a_passkey(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No catalogue row combines the two today, so a made-up row proves the rule."""
    row = replace(
        TABLE["module.settings.set"],
        id="example.passkey_act",
        scope="actions:run:example.passkey_act",
        who=replace(
            TABLE["module.settings.set"].who,
            person_owner=Permission.ALLOWED_WITH_PASSKEY,
            token_agent=Permission.ALLOWED,
        ),
        phase="1",
    )
    monkeypatch.setattr(decide_module, "TABLE", {**TABLE, row.id: row})
    scopes = frozenset({"actions:run:example.passkey_act"})
    for_owner = Token("token-example", scopes, TokenKind.PERSONAL, acting_for=Role.OWNER)
    agent = Token("token-example", scopes)
    assert decide(agent, act(row.id), ctx(Channel.API)).outcome == Outcome.ALLOW
    assert decide(for_owner, act(row.id), ctx(Channel.API)).reason == Reason.NOT_PERMITTED


# -- channels -------------------------------------------------------------------------


def test_a_browser_only_action_is_refused_elsewhere() -> None:
    request = act("approval.decline")
    assert decide(OWNER, request, ctx(Channel.BROWSER)).outcome == Outcome.ALLOW
    assert decide(OWNER, request, ctx(Channel.API)).reason == Reason.WRONG_CHANNEL
    assert decide(OWNER, request, ctx(Channel.MACHINE)).reason == Reason.WRONG_CHANNEL


def test_a_machine_only_action_is_refused_from_the_browser() -> None:
    request = act("led.upgrade", Target("estate", "estate"))
    assert decide(OWNER, request, ctx(Channel.BROWSER)).reason == Reason.WRONG_CHANNEL
    assert decide(OWNER, request, ctx(Channel.MACHINE)).outcome == Outcome.ALLOW_WITH_PASSKEY


# -- passkey confirmation -----------------------------------------------------------


def test_a_passkey_act_is_allowed_only_with_a_confirmation_of_this_digest() -> None:
    request = act("module.register", Target("module", "module-1"))
    first = decide(OWNER, request, ctx())
    assert first.outcome == Outcome.ALLOW_WITH_PASSKEY
    assert first.digest is not None
    confirmed = decide(OWNER, request, ctx(confirmed_digest=first.digest))
    assert confirmed.outcome == Outcome.ALLOW
    assert confirmed.reason == Reason.CONFIRMED
    changed = replace(request, parameters={"kinds": ["example"]})
    other = decide(OWNER, changed, ctx(confirmed_digest=first.digest))
    assert other.outcome == Outcome.ALLOW_WITH_PASSKEY


def test_an_act_without_what_its_binding_covers_is_refused() -> None:
    """route.publish binds to the preview; without a preview digest nothing can be confirmed."""
    action = TABLE["route.publish"]
    request = act("route.publish", Target("thing", THING.id))
    assert decide(OWNER, request, ctx()).reason == Reason.ACT_INCOMPLETE
    shown = replace(request, shown={"preview_digest": "a" * 64})
    assert decide(OWNER, shown, ctx()).outcome == Outcome.ALLOW_WITH_PASSKEY
    assert act_digest(action, shown, OWNER.ref) != act_digest(
        action, replace(shown, shown={"preview_digest": "b" * 64}), OWNER.ref
    )


def test_parameter_keys_must_be_text() -> None:
    with pytest.raises(ValueError, match="keys must be text"):
        Act("thing.retire", THING, parameters={1: "one"})  # type: ignore[dict-item]
    with pytest.raises(ValueError, match="keys must be text"):
        Act("thing.retire", THING, parameters={"nested": {2: "two"}})
    with pytest.raises(ValueError, match="not plain JSON"):
        Act("thing.retire", THING, parameters={"when": object()})


# -- derived classes come from trusted facts ---------------------------------------

JOB = Target("thing", "job-1")
JOB_AGENT = Token("token-example", frozenset({"actions:run:job.run_now"}))


def test_a_derived_class_tightens_the_table_never_loosens_it() -> None:
    def job(steps: str) -> Context:
        return ctx(Channel.API, facts=facts(job__run_now={"declared": True, "steps": steps}))

    assert decide(JOB_AGENT, act("job.run_now", JOB), job("own_results")).outcome == Outcome.ALLOW
    medium = decide(JOB_AGENT, act("job.run_now", JOB), job("changes_something"))
    assert medium.outcome == Outcome.NEEDS_APPROVAL
    high = decide(JOB_AGENT, act("job.run_now", JOB), job("deploy_publish_delete_spend"))
    assert high.reason == Reason.TOO_HIGH_FOR_ACTOR
    person_high = replace(job("deploy_publish_delete_spend"), channel=Channel.BROWSER)
    assert decide(OPERATOR, act("job.run_now", JOB), person_high).outcome == (
        Outcome.ALLOW_WITH_PASSKEY
    )


def test_a_derived_action_without_trusted_facts_is_refused() -> None:
    assert decide(OWNER, act("job.run_now", JOB), ctx()).reason == Reason.CLASS_UNKNOWN
    no_source = ctx(facts=None)
    assert decide(OWNER, act("job.run_now", JOB), no_source).reason == Reason.CLASS_UNKNOWN
    undeclared = ctx(facts=facts(job__run_now={"declared": False}))
    assert decide(OWNER, act("job.run_now", JOB), undeclared).reason == Reason.NOT_OFFERED


def test_a_requester_that_lies_in_the_parameters_gets_the_strict_outcome() -> None:
    """Principle 4: what the request says never lowers a class."""
    deploy = ctx(
        Channel.API,
        facts=facts(job__run_now={"declared": True, "steps": "deploy_publish_delete_spend"}),
    )
    lie = act("job.run_now", JOB, declared=True, steps="own_results", approved_class="low")
    assert decide(JOB_AGENT, lie, deploy).reason == Reason.TOO_HIGH_FOR_ACTOR

    # Without trusted facts the lie is not believed either.
    assert decide(JOB_AGENT, lie, ctx(Channel.API)).reason == Reason.CLASS_UNKNOWN

    scene_agent = Token("token-example", frozenset({"actions:run:house.scene.activate"}))
    opens = ctx(
        Channel.API, facts=facts(house__scene__activate={"expanded_effects": ["opens_house"]})
    )
    scene = act(
        "house.scene.activate", Target("scene", "scene-1"), expanded_effects=["sets_device"]
    )
    assert decide(scene_agent, scene, opens).reason == Reason.TOO_HIGH_FOR_ACTOR

    retention = ctx(facts=facts(audit__retention__set={"direction": "shorter"}))
    claims_longer = act("audit.retention.set", Target("estate", "estate"), direction="longer")
    decision = decide(OWNER, claims_longer, retention)
    assert decision.action_class == HIGH
    assert decision.outcome == Outcome.ALLOW_WITH_PASSKEY


def test_the_digest_covers_the_facts_the_class_came_from() -> None:
    action = TABLE["house.scene.activate"]
    request = act("house.scene.activate", Target("scene", "scene-1"))
    one = ClassFacts({"expanded_effects": ["sets_device"]})
    two = ClassFacts({"expanded_effects": ["sets_device", "closes_house"]})
    assert act_digest(action, request, "token:x", one) != act_digest(
        action, request, "token:x", two
    )


# -- texts ------------------------------------------------------------------------


@pytest.mark.parametrize("reason", list(Reason), ids=[r.value for r in Reason])
def test_every_reason_has_a_text_in_english_and_dutch(reason: Reason) -> None:
    for language in i18n.LANGUAGES:
        assert i18n.translate(reason.i18n_key, language)


def test_a_decision_explains_itself() -> None:
    decision = decide(VIEWER, act("thing.register"), ctx())
    assert decision.i18n_key == "policy.reason.not_permitted"
    assert decision.explain("en") != decision.explain("nl")
    assert decide(OWNER, act("thing.register"), ctx()).explain() == ""
