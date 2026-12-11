"""Strict validation of the action catalogue.

The catalogue is ``docs/design/policy/actions.yaml``. This module knows its
words (fields, effects, classes, actors, permissions, bindings, phases) and
turns the parsed file into :class:`~led.common.policy.model.Action` rows, or
fails with every problem it found. It never reads YAML itself: the generator
does that, so the runtime needs no YAML parser.

Besides the shape of each field it enforces the fixed rules of the catalogue
header and of 02 Policy that can be read from a row alone:

- an irreversible action is high;
- a high action is never open to a token or to the Concierge;
- a non-derived class is at least the highest floor among its effects;
- ``derived_from`` is present exactly when the class is derived, and every
  derived action has a rule in :mod:`led.common.policy.derived`;
- a token or an acting Concierge needs a scope, and ``actions:run:<action>``
  names the action itself;
- a passkey or an approval needs something to bind to.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from typing import Any

from led.common.policy.model import (
    Action,
    ActionClass,
    ActorKind,
    Binding,
    Channel,
    NotOffered,
    Permission,
    Who,
)


class CatalogueError(ValueError):
    """The catalogue breaks its own rules. ``problems`` lists each one."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("the action catalogue is not valid:\n  " + "\n  ".join(problems))
        self.problems = problems


TOP_LEVEL = frozenset({"actions", "not_offered"})
REQUIRED_FIELDS = frozenset(
    {
        "id",
        "module",
        "domain",
        "kind",
        "summary",
        "effects",
        "class",
        "reversible",
        "executor",
        "who",
        "scope",
        "approval_binds_to",
        "phase",
        "source",
    }
)
OPTIONAL_FIELDS = frozenset({"derived_from", "undo", "channel", "space_bound", "open_question"})
NOT_OFFERED_FIELDS = frozenset({"what", "reason"})

MODULES = frozenset(
    {
        "core",
        "notifications",
        "signals",
        "reception",
        "estate",
        "services",
        "hardware",
        "backups",
        "routes",
        "exposure",
        "models",
        "agents-hub",
        "concierge",
        "projects",
        "design",
        "access",
        "vault",
        "privacy",
        "posture",
        "handbook",
        "logs",
        "memory",
        "house",
        "lounge-feeds",
        "lounge-reading-list",
    }
)
DOMAINS = frozenset(
    {
        "estate",
        "reception",
        "infrastructure",
        "ai",
        "studio",
        "security",
        "knowledge",
        "memory",
        "house",
        "lounge",
    }
)
EXECUTORS = frozenset(
    {
        "led-gateway",
        "led-vault",
        "led-proxy",
        "led-operator",
        "led-egress",
        "led-memory",
        "led-house",
        "all-stores",
        "led-cli",
        "forgetting job",
    }
)
PHASES = frozenset(
    {str(n) for n in range(1, 9)}
    | {
        "after-1",
        "later",
        "house-reading",
        "house-controls",
        "memory-reading",
        "memory-agents",
        "memory-forgetting",
    }
)

# Each effect tag with the lowest class it allows. ``inherits`` has none: an
# action with it takes the class of what it approves, starts or sets.
EFFECT_FLOORS: Mapping[str, ActionClass | None] = {
    "none_beyond_record": ActionClass.LOW,
    "creates_draft": ActionClass.LOW,
    "acknowledges": ActionClass.LOW,
    "narrows": ActionClass.LOW,
    "delegates_access": ActionClass.LOW,
    "revokes_access": ActionClass.LOW,
    "pauses_work": ActionClass.LOW,
    "starts_work": ActionClass.LOW,
    "fetches_outside": ActionClass.LOW,
    "sends_outside": ActionClass.LOW,
    "sets_device": ActionClass.LOW,
    "copies_data": ActionClass.MEDIUM,
    "changes_config": ActionClass.LOW,
    "changes_who_is_told": ActionClass.MEDIUM,
    "lowers_watch": ActionClass.MEDIUM,
    "interrupts_service": ActionClass.MEDIUM,
    "changes_reach": ActionClass.MEDIUM,
    "changes_software": ActionClass.MEDIUM,
    "replaces_state": ActionClass.MEDIUM,
    "writes_secret": ActionClass.MEDIUM,
    "closes_house": ActionClass.MEDIUM,
    "exposes_publicly": ActionClass.HIGH,
    "grants_access": ActionClass.HIGH,
    "opens_space": ActionClass.HIGH,
    "adds_destination": ActionClass.HIGH,
    "changes_secret_destination": ActionClass.HIGH,
    "reveals_secret": ActionClass.HIGH,
    "deletes_data": ActionClass.HIGH,
    "spends_money": ActionClass.HIGH,
    "opens_house": ActionClass.HIGH,
    "inherits": None,
}

# Gateway scopes are module:action[:object] (02 Scopes); these are the modules.
SCOPE_MODULES = frozenset(
    {"estate", "reception", "signals", "hub", "routes", "actions", "concierge", "tokens", "audit"}
)
# Vault and Memory grants are written as phrases in the catalogue; a token
# covers one only by holding that exact grant.
GRANT_SCOPES = frozenset(
    {
        "vault grant that may delegate",
        "write:<folder> (vault grant)",
        "use:<consumer> (vault grant)",
        "Memory grant for that collection or topic",
    }
)
# A medium act is never open to a token or the Concierge without approval
# (02 Policy), except where a standing approval given by a person stands in for
# it. Each exception carries its reason; keep this list short.
MEDIUM_OPEN_TO_AGENTS: Mapping[str, str] = {
    "vault.entry.put": (
        "the vault write grant for that folder is the standing approval, given by a person "
        "with a passkey (16 Open questions)"
    ),
}
_ID = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+")
_SCOPE = re.compile(r"[a-z]+(:([a-z0-9_.-]+|<[a-z]+>))+")


def _text(problems: list[str], where: str, name: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        problems.append(f"{where}: {name} must be a non-empty text, not {value!r}")
        return ""
    return value


def _word(
    problems: list[str], where: str, name: str, value: object, allowed: Collection[str]
) -> str:
    if not isinstance(value, str) or value not in allowed:
        problems.append(f"{where}: unknown {name} {value!r}")
        return ""
    return value


def scope_problem(action_id: str, scope: str) -> str | None:
    """Why a scope is not valid for this action, or None."""
    if scope in GRANT_SCOPES:
        return None
    if not _SCOPE.fullmatch(scope):
        return f"unknown scope {scope!r}"
    module = scope.split(":", 1)[0]
    if module not in SCOPE_MODULES:
        return f"scope {scope!r} names an unknown module {module!r}"
    if scope.startswith("actions:run:") and scope != f"actions:run:{action_id}":
        return f"scope {scope!r} must be actions:run:{action_id}"
    return None


def _row(raw: object, index: int, problems: list[str]) -> Action | None:
    where = f"actions[{index}]"
    if not isinstance(raw, dict):
        problems.append(f"{where}: an action must be a mapping")
        return None
    if isinstance(raw.get("id"), str):
        where = f"{where} {raw['id']}"
    before = len(problems)
    fields = set(raw)
    for name in sorted(fields - REQUIRED_FIELDS - OPTIONAL_FIELDS):
        problems.append(f"{where}: unknown field {name!r}")
    for name in sorted(REQUIRED_FIELDS - fields):
        problems.append(f"{where}: missing field {name!r}")
    if len(problems) > before:
        return None

    action_id = _text(problems, where, "id", raw["id"])
    if action_id and not _ID.fullmatch(action_id):
        problems.append(f"{where}: id {action_id!r} is not a dotted lower-case name")
    module = _word(problems, where, "module", raw["module"], MODULES)
    domain = _word(problems, where, "domain", raw["domain"], DOMAINS)
    kind = _text(problems, where, "kind", raw["kind"])
    summary = _text(problems, where, "summary", raw["summary"])
    source = _text(problems, where, "source", raw["source"])

    effects_raw = raw["effects"]
    effects: list[str] = []
    if not isinstance(effects_raw, list) or not effects_raw:
        problems.append(f"{where}: effects must be a non-empty list")
    else:
        for tag in effects_raw:
            effects.append(_word(problems, where, "effect", tag, EFFECT_FLOORS))
        if len(set(effects)) != len(effects):
            problems.append(f"{where}: an effect is listed twice")

    action_class = _word(problems, where, "class", raw["class"], set(ActionClass))
    derived_from = raw.get("derived_from")
    if action_class == ActionClass.DERIVED:
        _text(problems, where, "derived_from", derived_from)
    elif derived_from is not None:
        problems.append(f"{where}: derived_from is only for class derived")

    reversible_raw = raw["reversible"]
    if reversible_raw not in ("yes", "no"):
        problems.append(f"{where}: reversible must be the text 'yes' or 'no'")
    reversible = reversible_raw == "yes"
    undo = raw.get("undo")
    if reversible:
        _text(problems, where, "undo", undo)
    elif undo is not None:
        problems.append(f"{where}: an irreversible action has no undo")

    executor_raw = raw["executor"]
    executors = executor_raw if isinstance(executor_raw, list) else [executor_raw]
    executor = [_word(problems, where, "executor", e, EXECUTORS) for e in executors]
    if not executors:
        problems.append(f"{where}: executor must not be empty")

    who_raw = raw["who"]
    permissions: dict[str, Permission] = {}
    if not isinstance(who_raw, dict):
        problems.append(f"{where}: who must be a mapping")
    else:
        for actor in sorted(set(who_raw) - set(ActorKind)):
            problems.append(f"{where}: unknown actor {actor!r} in who")
        for actor in ActorKind:
            if actor not in who_raw:
                problems.append(f"{where}: who has no value for {actor.value}")
                continue
            value = _word(problems, where, "permission", who_raw[actor], set(Permission))
            if value:
                permissions[actor.value] = Permission(value)

    scope_raw = _text(problems, where, "scope", raw["scope"])
    scope = None if scope_raw == "none" else scope_raw
    if scope is not None and action_id:
        problem = scope_problem(action_id, scope)
        if problem:
            problems.append(f"{where}: {problem}")

    binding = _word(problems, where, "approval_binds_to", raw["approval_binds_to"], set(Binding))
    phase_raw = raw["phase"]
    phase = str(phase_raw) if isinstance(phase_raw, int | str) else ""
    _word(problems, where, "phase", phase, PHASES)

    channel = raw.get("channel")
    if channel is not None:
        _word(problems, where, "channel", channel, {Channel.BROWSER, Channel.MACHINE})
    space_bound = raw.get("space_bound", False)
    if space_bound is not True and "space_bound" in raw:
        problems.append(f"{where}: space_bound is either true or left out")
    open_question = raw.get("open_question")
    if open_question is not None:
        _text(problems, where, "open_question", open_question)

    if len(problems) > before or len(permissions) != len(ActorKind):
        return None

    row = Action(
        id=action_id,
        module=module,
        domain=domain,
        kind=kind,
        summary=summary,
        effects=tuple(effects),
        action_class=ActionClass(action_class),
        derived_from=derived_from if isinstance(derived_from, str) else None,
        reversible=reversible,
        undo=undo if isinstance(undo, str) else None,
        executor=tuple(executor),
        who=Who(**permissions),
        scope=scope,
        approval_binds_to=Binding(binding),
        phase=phase,
        source=source,
        channel=Channel(channel) if isinstance(channel, str) else None,
        space_bound=space_bound is True,
        open_question=open_question if isinstance(open_question, str) else None,
    )
    problems.extend(f"{where}: {p}" for p in rule_problems(row))
    return row


def rule_problems(action: Action) -> list[str]:
    """The fixed rules a single row must keep."""
    problems = []
    who = action.who
    if not action.reversible and action.action_class != ActionClass.HIGH:
        problems.append("an irreversible action must be high")
    if action.action_class == ActionClass.HIGH:
        for actor in (ActorKind.TOKEN_AGENT, ActorKind.CONCIERGE):
            if who.of(actor) != Permission.NEVER:
                problems.append(f"a high action is never open to {actor.value}")
    if action.action_class != ActionClass.DERIVED:
        if "inherits" in action.effects:
            problems.append("only a derived action can have the effect 'inherits'")
        floors = [EFFECT_FLOORS[e] for e in action.effects]
        floor = max((f for f in floors if f is not None), key=lambda c: c.rank)
        if action.action_class.rank < floor.rank:
            problems.append(f"class {action.action_class} is below its effects' floor {floor}")
    if action.action_class == ActionClass.MEDIUM and action.id not in MEDIUM_OPEN_TO_AGENTS:
        for actor in (ActorKind.TOKEN_AGENT, ActorKind.CONCIERGE):
            if who.of(actor) == Permission.ALLOWED:
                problems.append(f"a medium action needs approval for {actor.value}")
    if who.token_agent == Permission.ALLOWED_WITH_PASSKEY:
        problems.append("a token never does an act that needs a passkey")
    if who.token_agent != Permission.NEVER and action.scope is None:
        problems.append("a token needs a scope to ask for this action")
    if who.concierge == Permission.ALLOWED and action.scope is None:
        problems.append("the Concierge needs a scope to do this action")
    asks = {Permission.ALLOWED_WITH_PASSKEY, Permission.NEEDS_APPROVAL}
    if action.approval_binds_to == Binding.NONE and asks & {who.of(a) for a in ActorKind}:
        problems.append("a passkey or an approval needs approval_binds_to other than none")
    return problems


def validate(
    data: object, derived_rules: Collection[str] | None = None
) -> tuple[tuple[Action, ...], tuple[NotOffered, ...]]:
    """Check the parsed catalogue and return its rows, or raise CatalogueError.

    ``derived_rules`` is the set of action ids that have a derived-class rule;
    when given, a derived action without one, or a rule without a derived
    action, is a problem.
    """
    problems: list[str] = []
    if not isinstance(data, dict):
        raise CatalogueError(["the catalogue must be a mapping with actions and not_offered"])
    for name in sorted(set(data) - TOP_LEVEL):
        problems.append(f"unknown top-level field {name!r}")
    for name in sorted(TOP_LEVEL - set(data)):
        problems.append(f"missing top-level field {name!r}")
    raw_actions: Any = data.get("actions")
    raw_not_offered: Any = data.get("not_offered")

    actions: list[Action] = []
    seen: set[str] = set()
    if not isinstance(raw_actions, list) or not raw_actions:
        problems.append("actions must be a non-empty list")
        raw_actions = []
    for index, raw in enumerate(raw_actions):
        row = _row(raw, index, problems)
        if row is None:
            continue
        if row.id in seen:
            problems.append(f"actions[{index}]: duplicate id {row.id!r}")
        seen.add(row.id)
        actions.append(row)

    not_offered: list[NotOffered] = []
    if not isinstance(raw_not_offered, list):
        problems.append("not_offered must be a list")
        raw_not_offered = []
    for index, raw in enumerate(raw_not_offered):
        where = f"not_offered[{index}]"
        if not isinstance(raw, dict) or set(raw) != NOT_OFFERED_FIELDS:
            problems.append(f"{where}: must have exactly the fields what and reason")
            continue
        what = _text(problems, where, "what", raw["what"])
        reason = _text(problems, where, "reason", raw["reason"])
        if what in seen:
            problems.append(f"{where}: {what!r} is also an action")
        not_offered.append(NotOffered(what, reason))
    whats = [n.what for n in not_offered]
    for what in sorted({w for w in whats if whats.count(w) > 1}):
        problems.append(f"not_offered: duplicate {what!r}")

    by_id = {a.id: a for a in actions}
    for action_id in sorted(MEDIUM_OPEN_TO_AGENTS):
        row = by_id.get(action_id)
        open_to_agent = row is not None and Permission.ALLOWED in (
            row.who.token_agent,
            row.who.concierge,
        )
        if row is None or row.action_class != ActionClass.MEDIUM or not open_to_agent:
            problems.append(f"{action_id}: listed as a medium exception but it is not one")

    if derived_rules is not None:
        derived = {a.id for a in actions if a.action_class == ActionClass.DERIVED}
        for action_id in sorted(derived - set(derived_rules)):
            problems.append(f"{action_id}: derived action without a rule in derived.py")
        for action_id in sorted(set(derived_rules) - derived):
            problems.append(f"{action_id}: a derived rule for an action that is not derived")

    if problems:
        raise CatalogueError(problems)
    return tuple(actions), tuple(not_offered)
