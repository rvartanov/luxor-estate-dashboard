"""Rules that settle the class of a ``derived`` action per request.

Each catalogue row with ``class: derived`` says in words (``derived_from``)
how its class follows from what it sets or starts. Here each of those texts is
one small function over **trusted facts**: what was declared at registration,
the module's tier, the effects the executor expanded, the direction worked
out from the current value. The facts come from the trusted side of LED (the
register, the module gate, the executor), never from the requester: text in a
request never grants authority (principle 4). A rule reads only the keys it
names; a missing or unknown value raises :class:`ClassUnknownError`, so a
request whose effects cannot be read is refused, never guessed low.

The generator refuses a derived action that has no rule here, and a rule for
an action that is not derived.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from types import MappingProxyType

from led.common.policy.catalogue import EFFECT_FLOORS
from led.common.policy.model import ActionClass, highest

Facts = Mapping[str, object]
Rule = Callable[[Facts], ActionClass]

LOW, MEDIUM, HIGH = ActionClass.LOW, ActionClass.MEDIUM, ActionClass.HIGH


class ClassUnknownError(ValueError):
    """The request does not say enough to settle its class."""


class NotOfferedError(ValueError):
    """The request asks for something LED does not offer (an undeclared job or pipeline)."""


def _choice(params: Facts, key: str, allowed: tuple[str, ...]) -> str:
    value = params.get(key)
    if not isinstance(value, str) or value not in allowed:
        raise ClassUnknownError(f"{key} must be one of {', '.join(allowed)}")
    return value


def _flag(params: Facts, key: str) -> bool:
    value = params.get(key)
    if not isinstance(value, bool):
        raise ClassUnknownError(f"{key} must be true or false")
    return value


def _class(params: Facts, key: str) -> ActionClass:
    return ActionClass(_choice(params, key, (LOW.value, MEDIUM.value, HIGH.value)))


def expanded_class(params: Facts, key: str = "expanded_effects") -> ActionClass:
    """The highest floor among a list of expanded effect tags.

    An empty list, an unknown tag or ``inherits`` (an effect that was not
    expanded) leaves the class unknown.
    """
    tags = params.get(key)
    if not isinstance(tags, list | tuple) or not tags:
        raise ClassUnknownError(f"{key} must be a non-empty list of effect tags")
    floors = []
    for tag in tags:
        floor = EFFECT_FLOORS.get(tag) if isinstance(tag, str) else None
        if floor is None:
            raise ClassUnknownError(f"{tag!r} is not an expanded effect")
        floors.append(floor)
    return highest(*floors)


DATA_CLASSES = ("public", "private", "personal", "intimate")
SHORTER_OR_LONGER = ("shorter", "longer")


def module_enable(p: Facts) -> ActionClass:
    """Medium for a display module; high for a powered module or one that reads
    personal or intimate data, because credentials are issued to it."""
    tier = _choice(p, "module_tier", ("display", "powered"))
    data_class = _choice(p, "data_class", DATA_CLASSES)
    if tier == "powered" or data_class in ("personal", "intimate"):
        return HIGH
    return MEDIUM


def module_disable(p: Facts) -> ActionClass:
    """Medium; high when the module raises safety signals or keeps something closed."""
    if _flag(p, "raises_safety_signals") or _flag(p, "keeps_something_closed"):
        return HIGH
    return MEDIUM


def notification_disclosure_set(p: Facts) -> ActionClass:
    """Low when quieter or for public and private domains; high when more open
    for a personal, intimate or House domain."""
    direction = _choice(p, "direction", ("quieter", "more_open"))
    data_class = _choice(p, "data_class", DATA_CLASSES)
    house = _flag(p, "house_domain")
    if direction == "more_open" and (house or data_class in ("personal", "intimate")):
        return HIGH
    return LOW


def shorter_deletes(p: Facts) -> ActionClass:
    """Low when it lengthens the period; high when it shortens it, because data is deleted."""
    return HIGH if _choice(p, "direction", SHORTER_OR_LONGER) == "shorter" else LOW


def register_suggestion_accept(p: Facts) -> ActionClass:
    """Low for a thing with hand-kept facts; medium when acceptance starts probes or routing."""
    return MEDIUM if _flag(p, "starts_probes_or_routing") else LOW


def approval_grant(p: Facts) -> ActionClass:
    """The class of the approved act."""
    return _class(p, "approved_class")


def _declared_steps(p: Facts) -> ActionClass:
    if not _flag(p, "declared"):
        raise NotOfferedError("steps that are not declared are not run from LED")
    steps = _choice(p, "steps", ("own_results", "changes_something", "deploy_publish_delete_spend"))
    return {"own_results": LOW, "changes_something": MEDIUM}.get(steps, HIGH)


def job_run_now(p: Facts) -> ActionClass:
    """As declared per job: low when it only reads or writes its own results,
    medium when it changes something, high with a deploy, publish, delete or
    spending step. Undeclared is not offered."""
    return _declared_steps(p)


def pipeline_rerun(p: Facts) -> ActionClass:
    """Low only when a person declared the pipeline has no deploy, publish,
    delete or spending step; high with such a step; undeclared is not offered."""
    steps = _declared_steps(p)
    if steps == MEDIUM:
        raise ClassUnknownError("a pipeline is declared as own_results or with a risky step")
    return steps


def route_restore(p: Facts) -> ActionClass:
    """The class of the state it restores: medium, high when a route becomes public again."""
    return HIGH if _flag(p, "restores_public") else MEDIUM


def mcp_server_access_set(p: Facts) -> ActionClass:
    """Low when it removes users; high when it adds one."""
    return HIGH if _flag(p, "adds_users") else LOW


def log_redaction_set(p: Facts) -> ActionClass:
    """Low when it redacts more; high when it redacts less."""
    return HIGH if _choice(p, "direction", ("more", "less")) == "less" else LOW


def memory_curation_decide(p: Facts) -> ActionClass:
    """The class of what is accepted: low for a fact or page, high for a contact merge."""
    accepts = _choice(p, "accepts", ("fact", "page", "contact_merge"))
    return HIGH if accepts == "contact_merge" else LOW


def memory_collection_sensitivity_set(p: Facts) -> ActionClass:
    """Low when stricter; high when milder."""
    return HIGH if _choice(p, "direction", ("stricter", "milder")) == "milder" else LOW


def house_reading_set(p: Facts) -> ActionClass:
    """Low when it reads less; high when it reads more. Reading less never
    drops a safety source without a passkey, so that is high as well."""
    reads = _choice(p, "direction", ("less", "more"))
    if reads == "more" or _flag(p, "drops_safety_source"):
        return HIGH
    return LOW


def house_room_presence_set(p: Facts) -> ActionClass:
    """Low when hidden; high when shown, because presence says when someone is at home."""
    return HIGH if _choice(p, "presence", ("hidden", "shown")) == "shown" else LOW


def house_device_set(p: Facts) -> ActionClass:
    """Low for comfort devices as confirmed at the registration gate; a device
    whose effect opens the house is high. A device not confirmed as comfort
    has no class LED can trust, so it is refused."""
    effects = expanded_class(p)
    if effects == HIGH:
        return HIGH
    if not _flag(p, "confirmed_comfort"):
        raise ClassUnknownError("only devices confirmed as comfort are set from LED")
    return effects


def house_automation_switch(p: Facts) -> ActionClass:
    """The class of what the automation does when on, and of what stops when
    off: switching off the one that arms the alarm is high. Unknown effects
    are refused."""
    if _choice(p, "switch", ("on", "off")) == "on":
        return expanded_class(p, "effects_when_on")
    stopped = expanded_class(p, "stops_when_off")
    stops = p.get("stops_when_off")
    if isinstance(stops, list | tuple) and "closes_house" in stops:
        return HIGH  # switching off what arms, locks or closes leaves the house open
    return stopped


def house_scene_activate(p: Facts) -> ActionClass:
    """The highest class of anything it sets, after expanding every automation
    it starts. Unknown effects are refused."""
    return expanded_class(p)


RULES: Mapping[str, Rule] = MappingProxyType(
    {
        "module.enable": module_enable,
        "module.disable": module_disable,
        "notification.disclosure.set": notification_disclosure_set,
        "audit.retention.set": shorter_deletes,
        "register.suggestion.accept": register_suggestion_accept,
        "measurement.retention.set": shorter_deletes,
        "approval.grant": approval_grant,
        "job.run_now": job_run_now,
        "route.rollback": route_restore,
        "route.recover": route_restore,
        "mcp_server.access.set": mcp_server_access_set,
        "pipeline.rerun": pipeline_rerun,
        "log.redaction.set": log_redaction_set,
        "memory.curation.decide": memory_curation_decide,
        "memory.undo_window.set": shorter_deletes,
        "memory.collection.sensitivity.set": memory_collection_sensitivity_set,
        "memory.collection.retention.set": shorter_deletes,
        "house.reading.set": house_reading_set,
        "house.room.presence.set": house_room_presence_set,
        "house.device.set": house_device_set,
        "house.automation.switch": house_automation_switch,
        "house.scene.activate": house_scene_activate,
    }
)
