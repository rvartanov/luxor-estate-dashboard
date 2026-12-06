"""One named test per derived class rule, read against its ``derived_from`` text.

The rules read trusted facts only; what a requester writes never reaches them
(see test_policy_decide.py for the lying requester).
"""

from __future__ import annotations

import pytest

from led.common.policy import derived
from led.common.policy.decide import TABLE
from led.common.policy.derived import ClassUnknownError, NotOfferedError
from led.common.policy.model import ActionClass

LOW, MEDIUM, HIGH = ActionClass.LOW, ActionClass.MEDIUM, ActionClass.HIGH


def _rule(action_id: str, **facts: object) -> ActionClass:
    return derived.RULES[action_id](facts)


def _unknown(action_id: str, **facts: object) -> None:
    with pytest.raises(ClassUnknownError):
        _rule(action_id, **facts)


def test_every_derived_action_has_a_rule_and_every_rule_an_action() -> None:
    derived_ids = {a.id for a in TABLE.values() if a.action_class == ActionClass.DERIVED}
    assert derived_ids == set(derived.RULES)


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
def test_derived_shorter_deletes(action_id: str) -> None:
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
    rule = "house.device.set"
    assert _rule(rule, expanded_effects=["sets_device"], confirmed_comfort=True) == LOW
    opens = ["sets_device", "opens_house"]
    assert _rule(rule, expanded_effects=opens, confirmed_comfort=False) == HIGH
    assert _rule(rule, expanded_effects=opens) == HIGH
    _unknown(rule, expanded_effects=["sets_device"], confirmed_comfort=False)
    _unknown(rule, expanded_effects=["sets_device"])
    _unknown(rule, expanded_effects=[], confirmed_comfort=True)


def test_derived_house_automation_switch() -> None:
    rule = "house.automation.switch"
    assert _rule(rule, switch="on", effects_when_on=["sets_device"]) == LOW
    assert _rule(rule, switch="on", effects_when_on=["sets_device", "opens_house"]) == HIGH
    assert _rule(rule, switch="off", stops_when_off=["sets_device"]) == LOW
    assert _rule(rule, switch="off", stops_when_off=["interrupts_service"]) == MEDIUM
    # Switching off the automation that arms the alarm is high (15 section 2).
    assert _rule(rule, switch="off", stops_when_off=["sets_device", "closes_house"]) == HIGH
    _unknown(rule, switch="off", effects_when_on=["sets_device"])
    _unknown(rule, switch="on", effects_when_on=["inherits"])
    _unknown(rule, effects_when_on=["sets_device"])


def test_derived_house_scene_activate() -> None:
    rule = "house.scene.activate"
    assert _rule(rule, expanded_effects=["sets_device"]) == LOW
    assert _rule(rule, expanded_effects=["sets_device", "closes_house"]) == MEDIUM
    assert _rule(rule, expanded_effects=["closes_house", "opens_house"]) == HIGH
    _unknown(rule, expanded_effects=["inherits"])
    _unknown(rule, expanded_effects=["runs_a_script"])
    _unknown(rule)


def test_each_derived_rule_has_a_named_test() -> None:
    """A new rule without its own test_derived_<rule name> fails here."""
    tested = {name.removeprefix("test_derived_") for name in globals() if name.startswith("test_")}
    rules = {f.__name__ for f in derived.RULES.values()}
    assert rules <= tested, sorted(rules - tested)
