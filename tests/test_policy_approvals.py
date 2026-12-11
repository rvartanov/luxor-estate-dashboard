"""Approvals: bound to the act, granted only by the owner in a browser, used once."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from led.common.policy import approvals
from led.common.policy.approvals import ApprovalLedger
from led.common.policy.catalogue import PHASES
from led.common.policy.decide import (
    Act,
    Actor,
    Approval,
    ApprovalRefusedError,
    ApprovalRequest,
    ClassFacts,
    Concierge,
    Context,
    Decision,
    Outcome,
    Person,
    Reason,
    Role,
    Target,
    Token,
    approval_holds,
    decide,
    grant_approval,
    grant_digest,
    request_approval,
)
from led.common.policy.model import Action, ActionClass, Channel
from led.common.storage import Store

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
OWNER = Person("owner-example", Role.OWNER)
OPERATOR = Person("operator-example", Role.OPERATOR)
AGENT = Token("token-example", frozenset({"actions:run:thing.retire"}))
THING = Target("thing", "example-host")


class Access:
    def may_read(self, actor: Actor, target: Target) -> bool:
        return True


@dataclass
class Facts:
    by_action: dict[str, dict[str, object]]

    def facts_for(self, action: Action, act: Act) -> ClassFacts | None:
        values = self.by_action.get(action.id)
        return ClassFacts(values) if values is not None else None


@pytest.fixture
def ledger(tmp_path: Path) -> Iterator[ApprovalLedger]:
    store = Store(tmp_path / "gateway.db", [approvals.SCHEMA])
    yield ApprovalLedger(store)
    store.close()


def ctx(ledger: ApprovalLedger, channel: Channel = Channel.API, **changes: object) -> Context:
    base = Context(
        access=Access(),
        channel=channel,
        phases=frozenset(PHASES),
        ledger=ledger,
        facts=Facts({}),
        now=NOW,
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def _asked(ledger: ApprovalLedger, request: Act, requester: Actor = AGENT) -> ApprovalRequest:
    decision = decide(requester, request, ctx(ledger))
    assert decision.outcome == Outcome.NEEDS_APPROVAL
    return request_approval(decision, requester, "request-1")


def _grant(
    ledger: ApprovalLedger,
    request: ApprovalRequest,
    approver: Actor = OWNER,
    expires: timedelta = timedelta(minutes=10),
    **changes: object,
) -> Approval:
    browser = ctx(ledger, Channel.BROWSER)
    if isinstance(approver, Person) and approver.role == Role.OWNER:
        browser = replace(browser, confirmed_digest=grant_digest(approver, browser, request))
    return grant_approval(approver, replace(browser, **changes), request, NOW + expires)  # type: ignore[arg-type]


def _run(ledger: ApprovalLedger, request: Act, approval: Approval, **changes: object) -> Decision:
    return decide(AGENT, request, replace(ctx(ledger, approval=approval), **changes))  # type: ignore[arg-type]


RETIRE = Act("thing.retire", THING, parameters={"reason": "replaced"}, revision="r1")


def test_an_approval_lets_the_exact_act_through(ledger: ApprovalLedger) -> None:
    approval = _grant(ledger, _asked(ledger, RETIRE))
    allowed = _run(ledger, RETIRE, approval)
    assert allowed.outcome == Outcome.ALLOW
    assert allowed.reason == Reason.APPROVED
    assert allowed.approval_request_id == "request-1"


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"parameters": {"reason": "something else"}}, id="parameters"),
        pytest.param({"target": Target("thing", "other-host")}, id="target"),
        pytest.param({"revision": "r2"}, id="revision"),
        pytest.param({"expires_at": "2026-01-02T00:00:00Z"}, id="expiry"),
    ],
)
def test_an_approval_is_void_when_the_act_changes(
    ledger: ApprovalLedger, change: Mapping[str, object]
) -> None:
    approval = _grant(ledger, _asked(ledger, RETIRE))
    changed = replace(RETIRE, **change)  # type: ignore[arg-type]
    decision = _run(ledger, changed, approval)
    assert decision.outcome == Outcome.NEEDS_APPROVAL
    assert decision.reason == Reason.APPROVAL_VOID


def test_an_approval_is_void_for_another_requester_or_when_expired(
    ledger: ApprovalLedger,
) -> None:
    approval = _grant(ledger, _asked(ledger, RETIRE))
    other = Token("token-other", AGENT.scopes)
    assert decide(other, RETIRE, ctx(ledger, approval=approval)).reason == Reason.APPROVAL_VOID
    late = _run(ledger, RETIRE, approval, now=NOW + timedelta(minutes=11))
    assert late.reason == Reason.APPROVAL_VOID


def test_an_approval_without_a_ledger_is_not_trusted(ledger: ApprovalLedger) -> None:
    approval = _grant(ledger, _asked(ledger, RETIRE))
    no_ledger = replace(ctx(ledger, approval=approval), ledger=None)
    assert decide(AGENT, RETIRE, no_ledger).reason == Reason.APPROVAL_VOID


def test_an_approval_works_once(ledger: ApprovalLedger) -> None:
    approval = _grant(ledger, _asked(ledger, RETIRE))
    first = _run(ledger, RETIRE, approval)
    assert first.outcome == Outcome.ALLOW
    assert first.digest is not None
    assert ledger.consume(approval.request_id, first.digest)
    second = _run(ledger, RETIRE, approval)
    assert second.outcome == Outcome.REFUSE
    assert second.reason == Reason.APPROVAL_USED
    assert not ledger.consume(approval.request_id, first.digest)


def test_an_approval_cannot_be_constructed_or_changed(ledger: ApprovalLedger) -> None:
    request = _asked(ledger, RETIRE)
    with pytest.raises(TypeError, match="only by grant_approval"):
        Approval(object(), request, OWNER.ref, NOW + timedelta(minutes=5))
    approval = _grant(ledger, request)
    with pytest.raises(AttributeError):
        approval.digest = "0" * 64
    with pytest.raises(TypeError):
        replace(approval, digest="0" * 64)  # type: ignore[type-var]


def test_the_requester_cannot_approve_itself(ledger: ApprovalLedger) -> None:
    request = _asked(ledger, RETIRE)
    own = replace(request, requester=OWNER.ref)
    with pytest.raises(ApprovalRefusedError) as caught:
        _grant(ledger, own)
    assert caught.value.reason == Reason.SELF_APPROVAL


@pytest.mark.parametrize(
    "approver",
    [AGENT, Concierge("concierge-example", frozenset()), OPERATOR],
    ids=["token", "concierge", "operator"],
)
def test_only_the_owner_approves(ledger: ApprovalLedger, approver: Actor) -> None:
    with pytest.raises(ApprovalRefusedError) as caught:
        _grant(ledger, _asked(ledger, RETIRE), approver)
    assert caught.value.reason == Reason.NOT_PERMITTED


def test_an_approval_is_given_only_in_a_browser_session(ledger: ApprovalLedger) -> None:
    with pytest.raises(ApprovalRefusedError) as caught:
        _grant(ledger, _asked(ledger, RETIRE), channel=Channel.API)
    assert caught.value.reason == Reason.WRONG_CHANNEL


def test_an_approval_needs_the_owners_passkey_on_the_grant(ledger: ApprovalLedger) -> None:
    request = _asked(ledger, RETIRE)
    with pytest.raises(ApprovalRefusedError) as caught:
        _grant(ledger, request, confirmed_digest=None)
    assert caught.value.reason == Reason.PASSKEY_NEEDED
    with pytest.raises(ApprovalRefusedError):
        _grant(ledger, request, confirmed_digest="f" * 64)


def test_a_scene_approval_is_void_when_its_expanded_effects_change(
    ledger: ApprovalLedger,
) -> None:
    """15 section 2: the executor expands again at run time and compares."""
    agent = Token("token-example", frozenset({"actions:run:house.scene.activate"}))
    scene = Act("house.scene.activate", Target("scene", "scene-1"))

    def expanded(*effects: str) -> Facts:
        return Facts({"house.scene.activate": {"expanded_effects": list(effects)}})

    shown = ctx(ledger, facts=expanded("sets_device", "closes_house"))
    asked = decide(agent, scene, shown)
    assert asked.outcome == Outcome.NEEDS_APPROVAL
    assert asked.action_class == ActionClass.MEDIUM
    approval = _grant(ledger, request_approval(asked, agent, "request-scene"))
    assert decide(agent, scene, replace(shown, approval=approval)).outcome == Outcome.ALLOW

    # The home system changed the scene after the approval: one more device.
    at_run = ctx(
        ledger,
        facts=expanded("sets_device", "closes_house", "interrupts_service"),
        approval=approval,
    )
    void = decide(agent, scene, at_run)
    assert void.reason == Reason.APPROVAL_VOID
    assert void.digest is not None
    assert not approval_holds(approval, scene, agent.ref, void.digest, NOW)

    # Now it unlocks a door: high, so no token can run it at all.
    opens = ctx(ledger, facts=expanded("sets_device", "opens_house"), approval=approval)
    refused = decide(agent, scene, opens)
    assert refused.reason == Reason.TOO_HIGH_FOR_ACTOR
    assert refused.action_class == ActionClass.HIGH
