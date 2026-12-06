"""One entry point: handlers run only through the registry, after the policy and the audit.

Two kinds of proof. At run time, a registered handler cannot be called
directly and runs only when the policy allows. In the code, a scan of every
file under ``led/`` refuses the ways around it: a second registry, reaching
into a registered handler, or naming a catalogue action anywhere but in a
registration or an :class:`Act`.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from led.common import audit
from led.common.audit import AuditChain
from led.common.policy.decide import (
    TABLE,
    Act,
    Actor,
    Context,
    Outcome,
    Person,
    Reason,
    Role,
    Target,
    decide,
)
from led.common.policy.model import Channel
from led.common.policy.record import decide_and_record, outcome_text, record
from led.common.policy.registry import (
    REGISTRY,
    ActionRegistry,
    PolicyBypassError,
    RegistrationError,
)
from led.common.storage import Store

LED = Path(__file__).resolve().parent.parent / "led"
POLICY = LED / "common" / "policy"
OWNER = Person("owner-example", Role.OWNER)
VIEWER = Person("viewer-example", Role.VIEWER)
THING = Target("thing", "example-host")


class Access:
    def may_read(self, actor: Actor, target: Target) -> bool:
        return target.id == THING.id


CONTEXT = Context(access=Access(), channel=Channel.BROWSER)


@pytest.fixture
def chain(tmp_path: Path) -> Iterator[AuditChain]:
    store = Store(tmp_path / "gateway.db", [audit.SCHEMA])
    yield AuditChain(store)
    store.close()


# -- the registry at run time ----------------------------------------------------


def test_only_catalogue_actions_can_be_registered_and_only_once() -> None:
    registry = ActionRegistry()
    with pytest.raises(RegistrationError, match="not in the policy table"):
        registry.handler("thing.teleport")

    @registry.handler("thing.register")
    def register_thing(act: Act) -> dict[str, object]:
        return {}

    with pytest.raises(RegistrationError, match="already has a handler"):
        registry.handler("thing.register")
    assert registry.registered() == {"thing.register"}


def test_a_registered_handler_cannot_be_called_directly() -> None:
    registry = ActionRegistry()

    @registry.handler("thing.register")
    def register_thing(act: Act) -> dict[str, object]:
        raise AssertionError("must not run")

    with pytest.raises(PolicyBypassError):
        register_thing(Act("thing.register", THING))


def test_perform_runs_the_handler_only_when_allowed_and_audits_every_decision(
    chain: AuditChain,
) -> None:
    registry = ActionRegistry()
    runs: list[Act] = []

    @registry.handler("thing.register")
    def register_thing(act: Act) -> dict[str, object]:
        runs.append(act)
        return {"registered": act.target.id}

    allowed = registry.perform(OWNER, Act("thing.register", THING), CONTEXT, chain)
    assert allowed.decision.outcome == Outcome.ALLOW
    assert allowed.result == {"registered": THING.id}

    refused = registry.perform(VIEWER, Act("thing.register", THING), CONTEXT, chain)
    assert refused.decision.reason == Reason.NOT_PERMITTED
    assert refused.result is None

    hidden = registry.perform(OWNER, Act("thing.register", Target("thing", "x")), CONTEXT, chain)
    assert hidden.decision.reason == Reason.NOT_FOUND

    assert len(runs) == 1
    entries = chain.entries()
    assert [e.actor for e in entries] == [OWNER.ref, VIEWER.ref, OWNER.ref]
    assert [json.loads(e.outcome)["decision"] for e in entries] == ["allow", "refuse", "refuse"]
    assert chain.verify().ok


def test_an_allowed_action_without_a_handler_is_refused_and_audited(chain: AuditChain) -> None:
    performed = ActionRegistry().perform(OWNER, Act("label.edit", THING), CONTEXT, chain)
    assert performed.decision.outcome == Outcome.REFUSE
    assert performed.decision.reason == Reason.NOT_AVAILABLE
    assert len(chain.entries()) == 1


def test_the_one_registry_holds_only_catalogue_actions() -> None:
    assert REGISTRY.registered() <= set(TABLE)


# -- the audit helper ---------------------------------------------------------------


def test_record_writes_a_decision_to_the_audit_chain(chain: AuditChain) -> None:
    request = Act("module.register", Target("thing", THING.id), parameters={"note": "private"})
    decision = decide(OWNER, request, CONTEXT)
    entry = record(chain, OWNER, request, decision)
    assert (entry.actor, entry.action, entry.target) == (
        "person:owner-example",
        "module.register",
        "thing:example-host",
    )
    outcome = json.loads(entry.outcome)
    assert outcome == {
        "format": "led-decision-1",
        "decision": "allow_with_passkey",
        "reason": None,
        "class": "high",
        "digest": decision.digest,
    }
    assert "private" not in entry.outcome, "parameter values stay out of the audit log"
    assert entry.outcome == outcome_text(decision)


def test_decide_and_record_audits_refusals_too(chain: AuditChain) -> None:
    decision = decide_and_record(VIEWER, Act("no.such.action", THING), CONTEXT, chain)
    assert decision.reason == Reason.UNKNOWN_ACTION
    (entry,) = chain.entries()
    assert json.loads(entry.outcome)["reason"] == "unknown_action"
    assert chain.verify().ok


# -- the code scan -------------------------------------------------------------------


def _docstrings(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def _allowed_ids(tree: ast.AST) -> set[int]:
    """Action-id literals in a registration (``.handler("…")``) or an ``Act(…)``."""
    ids = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name in ("handler", "Act") and node.args:
            ids.add(id(node.args[0]))
        if name == "Act":
            ids.update(id(k.value) for k in node.keywords if k.arg == "action_id")
    return ids


def bypasses(source: str, filename: str, action_ids: frozenset[str]) -> list[str]:
    """Every way around the registry in one source file."""
    tree = ast.parse(source, filename)
    found = []
    allowed = _allowed_ids(tree) | _docstrings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name == "ActionRegistry":
                found.append(f"{filename}:{node.lineno}: a second ActionRegistry")
        if isinstance(node, ast.Attribute) and node.attr in ("_run", "_function", "_handlers"):
            found.append(f"{filename}:{node.lineno}: reaches into the registry ({node.attr})")
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value in action_ids
            and id(node) not in allowed
        ):
            found.append(
                f"{filename}:{node.lineno}: names {node.value!r} outside a registration or an Act"
            )
    return found


def test_no_code_goes_around_the_registry() -> None:
    action_ids = frozenset(TABLE)
    found = []
    for path in sorted(LED.rglob("*.py")):
        if path.is_relative_to(POLICY):
            continue  # the policy itself, the table and the class rules
        found += bypasses(path.read_text(encoding="utf-8"), str(path.relative_to(LED)), action_ids)
    assert found == []


def test_the_scan_finds_each_kind_of_bypass() -> None:
    bad = '''
"""A docstring may name thing.register."""
from led.common.policy.registry import ActionRegistry, REGISTRY

mine = ActionRegistry()
handlers = {"thing.register": lambda body: body}
REGISTRY._handlers["thing.retire"]._run(None)
'''
    found = bypasses(bad, "bad.py", frozenset(TABLE))
    assert len(found) == 5, found
    assert any("a second ActionRegistry" in f for f in found)
    assert any("names 'thing.register'" in f for f in found)
    assert any("names 'thing.retire'" in f for f in found)
    assert any("(_handlers)" in f for f in found)
    assert any("(_run)" in f for f in found)


def test_the_scan_accepts_a_registration_and_an_act() -> None:
    good = """
from led.common.policy.decide import Act, Target
from led.common.policy.registry import REGISTRY

@REGISTRY.handler("thing.register")
def register_thing(act):
    return {}

def request(target):
    return Act("thing.register", target), Act(action_id="thing.retire", target=target)
"""
    assert bypasses(good, "good.py", frozenset(TABLE)) == []
