"""The policy function: order of checks, actors, scopes, phases, derived classes and approvals."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from led.common import i18n
from led.common.policy import decide as decide_module
from led.common.policy import derived
from led.common.policy.catalogue import PHASES
from led.common.policy.decide import (
    PHASE_1,
    TABLE,
    Act,
    Actor,
    Approval,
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
    approval_holds,
    approve,
    decide,
    scope_covers,
)
from led.common.policy.derived import ClassUnknownError, NotOfferedError
from led.common.policy.model import ActionClass, Channel, Permission

LOW, MEDIUM, HIGH = ActionClass.LOW, ActionClass.MEDIUM, ActionClass.HIGH
NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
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


THING = Target("thing", "example-host")
READ_ALL = Access(THING.id, "estate", "scene-1", "space-1", "job-1", "module-1")


def ctx(channel: Channel = Channel.BROWSER, **changes: object) -> Context:
    base = Context(access=READ_ALL, channel=channel, phases=ALL, now=NOW)
    return replace(base, **changes)  # type: ignore[arg-type]


def act(action_id: str, target: Target = THING, **parameters: object) -> Act:
    return Act(action_id, target, parameters=parameters, revision="r1")


# -- the order of the checks ------------------------------------------------------


def test_access_is_checked_before_the_action_is_looked_at() -> None:
    hidden = Target("thing", "someone-elses")
    for action_id in ("thing.register", "no.such.action", "script.run", "estate.rename"):
        decision = decide(VIEWER, act(action_id, hidden), ctx(phases=frozenset()))
        assert decision.outcome == Outcome.REFUSE
        assert decision.reason == Reason.NOT_FOUND


def test_a_space_bound_action_reads_as_absent_for_a_non_member() -> None:
    space = Target("space", "space-1", space_members=frozenset({"someone-else"}))
    action_id = "memory.space.open"
    assert TABLE[action_id].space_bound
    assert decide(OWNER, act(action_id, space), ctx()).reason == Reason.NOT_FOUND
    member = replace(space, space_members=frozenset({OWNER.id}))
    assert decide(OWNER, act(action_id, member), ctx()).outcome != Outcome.REFUSE


def test_unknown_and_not_offered_actions_are_refused() -> None:
    assert decide(OWNER, act("no.such.action"), ctx()).reason == Reason.UNKNOWN_ACTION
    assert decide(OWNER, act("script.run"), ctx()).reason == Reason.NOT_OFFERED
    assert decide(OWNER, act("command.run"), ctx()).reason == Reason.NOT_OFFERED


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


# -- the Concierge's modes ----------------------------------------------------------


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
    low = decide(wrong, act("thing.register"), ctx(Channel.API))
    assert low.outcome == Outcome.NEEDS_APPROVAL
    assert TABLE["thing.retire"].action_class == MEDIUM
    medium = decide(wrong, act("thing.retire"), ctx(Channel.API))
    assert medium.reason == Reason.SCOPE_MISSING


def test_a_token_without_the_scope_is_refused_when_nothing_can_bind() -> None:
    """signal.acknowledge binds to nothing, so it cannot become an approval request."""
    assert TABLE["signal.acknowledge"].action_class == LOW
    token = Token("token-example", frozenset({"estate:read"}))
    decision = decide(token, act("signal.acknowledge"), ctx(Channel.API))
    assert decision.reason == Reason.SCOPE_MISSING


def test_a_derived_act_without_the_scope_asks_only_when_it_comes_out_low() -> None:
    job = Target("thing", "job-1")
    token = Token("token-example", frozenset({"estate:read"}))
    low = act("job.run_now", job, declared=True, steps="own_results")
    medium = act("job.run_now", job, declared=True, steps="changes_something")
    assert decide(token, low, ctx(Channel.API)).outcome == Outcome.NEEDS_APPROVAL
    assert decide(token, medium, ctx(Channel.API)).reason == Reason.SCOPE_MISSING


def test_a_scope_with_a_named_object_is_covered_by_one_concrete_object() -> None:
    assert scope_covers("signals:raise:backup-job", "signals:raise:<source>")
    assert not scope_covers("signals:raise:<source>", "signals:raise:<source>")
    assert not scope_covers("signals:raise", "signals:raise:<source>")
    assert not scope_covers("signals:raise:a:b", "signals:raise:<source>")
    assert not scope_covers("estate:observe:example", "signals:raise:<source>")
    assert scope_covers("signals:work", "signals:work")
    assert not scope_covers("actions:run:*", "actions:run:thing.register")


def test_a_grant_phrase_is_covered_only_by_the_same_grant() -> None:
    grant = "use:<consumer> (vault grant)"
    assert scope_covers(grant, grant)
    assert not scope_covers("use:example (vault grant)", grant)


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
    with pytest.raises(ValueError, match="acting_for"):
        Token("token-example", scopes, TokenKind.PERSONAL)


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


# -- approvals bound to the act -----------------------------------------------------

AGENT = Token("token-example", frozenset({"actions:run:thing.retire"}))


def _approval(request: Act, expires: timedelta = timedelta(minutes=10)) -> Approval:
    return approve(
        TABLE[request.action_id], request, AGENT.ref, OWNER, NOW + expires, passkey_confirmed=True
    )


def test_an_approval_lets_the_exact_act_through() -> None:
    request = act("thing.retire", reason="replaced")
    asked = decide(AGENT, request, ctx(Channel.API))
    assert asked.outcome == Outcome.NEEDS_APPROVAL
    approval = _approval(request)
    assert approval.digest == asked.digest
    allowed = decide(AGENT, request, ctx(Channel.API, approval=approval))
    assert allowed.outcome == Outcome.ALLOW
    assert allowed.reason == Reason.APPROVED


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"parameters": {"reason": "something else"}}, id="parameters"),
        pytest.param({"target": Target("thing", "estate")}, id="target"),
        pytest.param({"revision": "r2"}, id="revision"),
        pytest.param({"expires_at": "2026-01-02T00:00:00Z"}, id="expiry"),
    ],
)
def test_an_approval_is_void_when_the_act_changes(change: Mapping[str, object]) -> None:
    request = act("thing.retire", reason="replaced")
    approval = _approval(request)
    changed = replace(request, **change)  # type: ignore[arg-type]
    decision = decide(AGENT, changed, ctx(Channel.API, approval=approval))
    assert decision.outcome == Outcome.NEEDS_APPROVAL
    assert decision.reason == Reason.APPROVAL_VOID


def test_an_approval_is_void_for_another_requester_or_when_expired() -> None:
    request = act("thing.retire", reason="replaced")
    other = Token("token-other", AGENT.scopes)
    approval = _approval(request)
    assert decide(other, request, ctx(Channel.API, approval=approval)).reason == (
        Reason.APPROVAL_VOID
    )
    late = ctx(Channel.API, approval=approval, now=NOW + timedelta(minutes=11))
    assert decide(AGENT, request, late).reason == Reason.APPROVAL_VOID


def test_a_medium_approval_needs_a_passkey_confirmation() -> None:
    request = act("thing.retire", reason="replaced")
    plain = replace(_approval(request), passkey_confirmed=False)
    assert decide(AGENT, request, ctx(Channel.API, approval=plain)).reason == (Reason.APPROVAL_VOID)


def test_a_scene_approval_is_void_when_its_expanded_effects_change() -> None:
    """15 section 2: the executor expands again at run time and compares."""
    action = TABLE["house.scene.activate"]
    agent = Token("token-example", frozenset({"actions:run:house.scene.activate"}))
    scene = Target("scene", "scene-1")
    shown = act(action.id, scene, expanded_effects=["sets_device", "closes_house"])
    asked = decide(agent, shown, ctx(Channel.API))
    assert asked.outcome == Outcome.NEEDS_APPROVAL
    assert asked.action_class == MEDIUM
    approval = approve(action, shown, agent.ref, OWNER, NOW + timedelta(minutes=5), True)
    assert decide(agent, shown, ctx(Channel.API, approval=approval)).outcome == Outcome.ALLOW

    # The home system changed the scene after the approval: one more device.
    at_run = act(
        action.id, scene, expanded_effects=["sets_device", "closes_house", "interrupts_service"]
    )
    assert not approval_holds(approval, action, at_run, agent.ref, MEDIUM, NOW)
    void = decide(agent, at_run, ctx(Channel.API, approval=approval))
    assert void.reason == Reason.APPROVAL_VOID

    # Now it unlocks a door: high, so no token can run it at all.
    opens = act(action.id, scene, expanded_effects=["sets_device", "opens_house"])
    refused = decide(agent, opens, ctx(Channel.API, approval=approval))
    assert refused.reason == Reason.TOO_HIGH_FOR_ACTOR
    assert refused.action_class == HIGH


# -- derived classes in the policy function -------------------------------------


def test_a_derived_class_tightens_the_table_never_loosens_it() -> None:
    job = Target("thing", "job-1")
    agent = Token("token-example", frozenset({"actions:run:job.run_now"}))
    low = act("job.run_now", job, declared=True, steps="own_results")
    medium = act("job.run_now", job, declared=True, steps="changes_something")
    high = act("job.run_now", job, declared=True, steps="deploy_publish_delete_spend")
    assert decide(agent, low, ctx(Channel.API)).outcome == Outcome.ALLOW
    assert decide(agent, medium, ctx(Channel.API)).outcome == Outcome.NEEDS_APPROVAL
    assert decide(agent, high, ctx(Channel.API)).reason == Reason.TOO_HIGH_FOR_ACTOR
    assert decide(OPERATOR, low, ctx()).outcome == Outcome.ALLOW
    assert decide(OPERATOR, high, ctx()).outcome == Outcome.ALLOW_WITH_PASSKEY


def test_a_derived_action_whose_effects_cannot_be_read_is_refused() -> None:
    job = Target("thing", "job-1")
    assert decide(OWNER, act("job.run_now", job), ctx()).reason == Reason.CLASS_UNKNOWN
    undeclared = act("job.run_now", job, declared=False)
    assert decide(OWNER, undeclared, ctx()).reason == Reason.NOT_OFFERED


def test_every_derived_action_has_a_rule_and_every_rule_an_action() -> None:
    derived_ids = {a.id for a in TABLE.values() if a.action_class == ActionClass.DERIVED}
    assert derived_ids == set(derived.RULES)


# -- one named test per derived rule ---------------------------------------------


def _rule(action_id: str, **p: object) -> ActionClass:
    return derived.RULES[action_id](p)


def _unknown(action_id: str, **p: object) -> None:
    with pytest.raises(ClassUnknownError):
        _rule(action_id, **p)


def test_derived_module_enable() -> None:
    assert _rule("module.enable", module_tier="display", data_class="private") == MEDIUM
    assert _rule("module.enable", module_tier="powered", data_class="public") == HIGH
    assert _rule("module.enable", module_tier="display", data_class="personal") == HIGH
    assert _rule("module.enable", module_tier="display", data_class="intimate") == HIGH
    _unknown("module.enable", module_tier="display")


def test_derived_module_disable() -> None:
    f = False
    assert _rule("module.disable", raises_safety_signals=f, keeps_something_closed=f) == MEDIUM
    assert _rule("module.disable", raises_safety_signals=True, keeps_something_closed=f) == HIGH
    assert _rule("module.disable", raises_safety_signals=f, keeps_something_closed=True) == HIGH
    _unknown("module.disable", raises_safety_signals="no", keeps_something_closed=f)


def test_derived_notification_disclosure_set() -> None:
    rule = "notification.disclosure.set"
    assert _rule(rule, direction="quieter", data_class="intimate", house_domain=True) == LOW
    assert _rule(rule, direction="more_open", data_class="private", house_domain=False) == LOW
    assert _rule(rule, direction="more_open", data_class="personal", house_domain=False) == HIGH
    assert _rule(rule, direction="more_open", data_class="public", house_domain=True) == HIGH
    _unknown(rule, direction="louder", data_class="public", house_domain=False)


@pytest.mark.parametrize(
    "action_id",
    [
        "audit.retention.set",
        "measurement.retention.set",
        "memory.undo_window.set",
        "memory.collection.retention.set",
    ],
)
def test_derived_retention_shorter_deletes(action_id: str) -> None:
    assert _rule(action_id, direction="longer") == LOW
    assert _rule(action_id, direction="shorter") == HIGH
    _unknown(action_id)


def test_derived_register_suggestion_accept() -> None:
    rule = "register.suggestion.accept"
    assert _rule(rule, starts_probes_or_routing=False) == LOW
    assert _rule(rule, starts_probes_or_routing=True) == MEDIUM
    _unknown(rule)


def test_derived_approval_grant() -> None:
    for cls in (LOW, MEDIUM, HIGH):
        assert _rule("approval.grant", approved_class=cls.value) == cls
    _unknown("approval.grant", approved_class="derived")


def test_derived_job_run_now() -> None:
    rule = "job.run_now"
    assert _rule(rule, declared=True, steps="own_results") == LOW
    assert _rule(rule, declared=True, steps="changes_something") == MEDIUM
    assert _rule(rule, declared=True, steps="deploy_publish_delete_spend") == HIGH
    with pytest.raises(NotOfferedError):
        _rule(rule, declared=False)
    _unknown(rule, declared=True, steps="anything")


def test_derived_pipeline_rerun() -> None:
    rule = "pipeline.rerun"
    assert _rule(rule, declared=True, steps="own_results") == LOW
    assert _rule(rule, declared=True, steps="deploy_publish_delete_spend") == HIGH
    _unknown(rule, declared=True, steps="changes_something")
    with pytest.raises(NotOfferedError):
        _rule(rule, declared=False, steps="own_results")


@pytest.mark.parametrize("action_id", ["route.rollback", "route.recover"])
def test_derived_route_restore(action_id: str) -> None:
    assert _rule(action_id, restores_public=False) == MEDIUM
    assert _rule(action_id, restores_public=True) == HIGH
    _unknown(action_id)


def test_derived_mcp_server_access_set() -> None:
    assert _rule("mcp_server.access.set", adds_users=False) == LOW
    assert _rule("mcp_server.access.set", adds_users=True) == HIGH
    _unknown("mcp_server.access.set")


def test_derived_log_redaction_set() -> None:
    assert _rule("log.redaction.set", direction="more") == LOW
    assert _rule("log.redaction.set", direction="less") == HIGH
    _unknown("log.redaction.set", direction="none")


def test_derived_memory_curation_decide() -> None:
    assert _rule("memory.curation.decide", accepts="fact") == LOW
    assert _rule("memory.curation.decide", accepts="page") == LOW
    assert _rule("memory.curation.decide", accepts="contact_merge") == HIGH
    _unknown("memory.curation.decide", accepts="anything")


def test_derived_memory_collection_sensitivity_set() -> None:
    rule = "memory.collection.sensitivity.set"
    assert _rule(rule, direction="stricter") == LOW
    assert _rule(rule, direction="milder") == HIGH
    _unknown(rule)


def test_derived_house_reading_set() -> None:
    rule = "house.reading.set"
    assert _rule(rule, direction="less", drops_safety_source=False) == LOW
    assert _rule(rule, direction="less", drops_safety_source=True) == HIGH
    assert _rule(rule, direction="more", drops_safety_source=False) == HIGH
    _unknown(rule, direction="less")


def test_derived_house_room_presence_set() -> None:
    assert _rule("house.room.presence.set", presence="hidden") == LOW
    assert _rule("house.room.presence.set", presence="shown") == HIGH
    _unknown("house.room.presence.set")


def test_derived_house_device_set() -> None:
    assert _rule("house.device.set", expanded_effects=["sets_device"]) == LOW
    assert _rule("house.device.set", expanded_effects=["sets_device", "opens_house"]) == HIGH
    _unknown("house.device.set", expanded_effects=[])


@pytest.mark.parametrize("action_id", ["house.automation.switch", "house.scene.activate"])
def test_derived_house_expanded_effects(action_id: str) -> None:
    assert _rule(action_id, expanded_effects=["sets_device"]) == LOW
    assert _rule(action_id, expanded_effects=["sets_device", "closes_house"]) == MEDIUM
    assert _rule(action_id, expanded_effects=["closes_house", "opens_house"]) == HIGH
    _unknown(action_id, expanded_effects=["inherits"])
    _unknown(action_id, expanded_effects=["runs_a_script"])
    _unknown(action_id)


def test_each_derived_rule_has_a_named_test() -> None:
    """A new rule without its own test fails here."""
    tested = {
        name.removeprefix("test_derived_")
        for name in globals()
        if name.startswith("test_derived_") and name != "test_derived_retention_shorter_deletes"
    }
    rules = {f.__name__ for f in derived.RULES.values()}
    named = {
        "module_enable",
        "module_disable",
        "notification_disclosure_set",
        "shorter_deletes",
        "register_suggestion_accept",
        "approval_grant",
        "job_run_now",
        "pipeline_rerun",
        "route_restore",
        "mcp_server_access_set",
        "log_redaction_set",
        "memory_curation_decide",
        "memory_collection_sensitivity_set",
        "house_reading_set",
        "house_room_presence_set",
        "house_device_set",
        "house_expanded",
    }
    assert rules == named
    assert named - {"shorter_deletes", "route_restore", "house_expanded"} <= tested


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
