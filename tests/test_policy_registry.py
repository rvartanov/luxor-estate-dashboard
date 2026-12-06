"""One entry point: handlers run only through the registry, after the policy and the audit.

Two kinds of proof. At run time, a registered handler runs only with a live
ticket that ``perform`` mints for one act after the policy allowed it. In the
code, a scan of every file under ``led/`` (the policy package included, except
the module that implements ``perform``) refuses the ways around it: a second
registry, ``.handler`` used other than as a decorator, reaching into the
registry's private parts, or naming a catalogue action anywhere but in a
registration, an ``Act`` or the policy's own tables.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from led.common import audit
from led.common.audit import AuditChain
from led.common.policy import approvals
from led.common.policy.approvals import ApprovalLedger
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
    Token,
    decide,
    grant_approval,
    grant_digest,
    request_approval,
)
from led.common.policy.model import Channel
from led.common.policy.record import DecisionLog, decide_and_record, outcome_text, record
from led.common.policy.registry import (
    REGISTRY,
    ActionRegistry,
    PolicyBypassError,
    RegistrationError,
    Ticket,
)
from led.common.storage import Store

LED = Path(__file__).resolve().parent.parent / "led"
POLICY = LED / "common" / "policy"
OWNER = Person("owner-example", Role.OWNER)
VIEWER = Person("viewer-example", Role.VIEWER)
THING = Target("thing", "example-host")
KEY = b"k" * 32
NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class Access:
    def may_read(self, actor: Actor, target: Target) -> bool:
        return target.id in (THING.id, "request-1")


CONTEXT = Context(access=Access(), channel=Channel.BROWSER)


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    store = Store(tmp_path / "gateway.db", [audit.SCHEMA, approvals.SCHEMA])
    yield store
    store.close()


@pytest.fixture
def log(store: Store) -> DecisionLog:
    return DecisionLog(AuditChain(store), KEY)


# -- the registry at run time ----------------------------------------------------


def test_only_catalogue_actions_can_be_registered_and_only_once() -> None:
    registry = ActionRegistry()
    with pytest.raises(RegistrationError, match="not in the policy table"):
        registry.handler("thing.teleport")

    @registry.handler("thing.register")
    def register_thing(act: Act, ticket: Ticket) -> dict[str, object]:
        return {}

    with pytest.raises(RegistrationError, match="already has a handler"):
        registry.handler("thing.register")
    assert registry.registered() == {"thing.register"}


def test_a_registered_handler_needs_a_live_ticket(log: DecisionLog) -> None:
    registry = ActionRegistry()
    kept: list[Ticket] = []

    @registry.handler("thing.register")
    def register_thing(act: Act, ticket: Ticket) -> dict[str, object]:
        kept.append(ticket)
        return {}

    request = Act("thing.register", THING)
    with pytest.raises(PolicyBypassError):
        register_thing(request, None)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match=r"only by ActionRegistry\.perform"):
        Ticket(object(), request, decide(OWNER, request, CONTEXT))

    assert registry.perform(OWNER, request, CONTEXT, log).decision.allowed
    with pytest.raises(PolicyBypassError):
        register_thing(request, kept[0])  # a used ticket is dead


def test_a_ticket_works_only_for_its_own_act(log: DecisionLog) -> None:
    registry = ActionRegistry()
    other = Act("thing.register", Target("thing", "other"))
    results: list[str] = []

    @registry.handler("thing.register")
    def register_thing(act: Act, ticket: Ticket) -> dict[str, object]:
        try:
            register_thing(other, ticket)
        except PolicyBypassError:
            results.append("refused")
        return {}

    registry.perform(OWNER, Act("thing.register", THING), CONTEXT, log)
    assert results == ["refused"]


def test_perform_runs_the_handler_only_when_allowed_and_audits_every_decision(
    log: DecisionLog,
) -> None:
    registry = ActionRegistry()
    runs: list[Act] = []

    @registry.handler("thing.register")
    def register_thing(act: Act, ticket: Ticket) -> dict[str, object]:
        runs.append(act)
        return {"registered": act.target.id}

    allowed = registry.perform(OWNER, Act("thing.register", THING), CONTEXT, log)
    assert allowed.decision.outcome == Outcome.ALLOW
    assert allowed.result == {"registered": THING.id}

    refused = registry.perform(VIEWER, Act("thing.register", THING), CONTEXT, log)
    assert refused.decision.reason == Reason.NOT_PERMITTED
    assert refused.result is None

    hidden = registry.perform(OWNER, Act("thing.register", Target("thing", "x")), CONTEXT, log)
    assert hidden.decision.reason == Reason.NOT_FOUND

    assert len(runs) == 1
    entries = log.chain.entries()
    assert [e.actor for e in entries] == [OWNER.ref, VIEWER.ref, OWNER.ref]
    assert [json.loads(e.outcome)["decision"] for e in entries] == ["allow", "refuse", "refuse"]
    assert log.chain.verify().ok


def test_an_allowed_action_without_a_handler_is_refused_and_audited(log: DecisionLog) -> None:
    performed = ActionRegistry().perform(OWNER, Act("label.edit", THING), CONTEXT, log)
    assert performed.decision.outcome == Outcome.REFUSE
    assert performed.decision.reason == Reason.NOT_AVAILABLE
    assert len(log.chain.entries()) == 1


def test_perform_uses_up_the_approval(store: Store, log: DecisionLog) -> None:
    ledger = ApprovalLedger(store)
    registry = ActionRegistry()
    runs: list[Act] = []

    @registry.handler("thing.retire")
    def retire(act: Act, ticket: Ticket) -> dict[str, object]:
        runs.append(act)
        return {}

    agent = Token("token-example", frozenset({"actions:run:thing.retire"}))
    request = Act("thing.retire", THING, revision="r1")
    api = Context(access=Access(), channel=Channel.API, ledger=ledger, now=NOW)
    asked = decide(agent, request, api)
    pending = request_approval(asked, agent, "request-1")
    browser = Context(access=Access(), channel=Channel.BROWSER, ledger=ledger, now=NOW)
    browser = Context(
        access=Access(),
        channel=Channel.BROWSER,
        ledger=ledger,
        now=NOW,
        confirmed_digest=grant_digest(OWNER, browser, pending),
    )
    approval = grant_approval(OWNER, browser, pending, NOW + timedelta(minutes=5))
    with_approval = Context(
        access=Access(), channel=Channel.API, ledger=ledger, now=NOW, approval=approval
    )
    first = registry.perform(agent, request, with_approval, log)
    assert first.decision.reason == Reason.APPROVED
    second = registry.perform(agent, request, with_approval, log)
    assert second.decision.reason == Reason.APPROVAL_USED
    assert len(runs) == 1


def test_the_one_registry_holds_only_catalogue_actions() -> None:
    assert REGISTRY.registered() <= set(TABLE)


# -- the audit helper ---------------------------------------------------------------


def test_record_writes_a_decision_to_the_audit_chain(log: DecisionLog) -> None:
    request = Act("module.register", Target("thing", THING.id), parameters={"note": "private"})
    decision = decide(OWNER, request, CONTEXT)
    entry = record(log, OWNER, request, decision)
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


def test_a_not_found_refusal_hides_the_target_id(log: DecisionLog) -> None:
    probe = Act("thing.register", Target("thing", "secret-project-host"))
    decision = decide_and_record(VIEWER, probe, CONTEXT, log)
    assert decision.reason == Reason.NOT_FOUND
    (entry,) = log.chain.entries()
    assert "secret-project-host" not in entry.target
    assert entry.target.startswith("thing:keyed:")
    again = decide_and_record(VIEWER, probe, CONTEXT, log)
    assert again.reason == Reason.NOT_FOUND
    assert log.chain.entries()[1].target == entry.target, "the same probe gives the same hash"
    other_key = DecisionLog(log.chain, b"o" * 32)
    record(other_key, VIEWER, probe, decision)
    assert log.chain.entries()[2].target != entry.target


def test_the_log_key_must_be_long_enough(log: DecisionLog) -> None:
    with pytest.raises(ValueError, match="at least 32 bytes"):
        DecisionLog(log.chain, b"short")


def test_decide_and_record_audits_refusals_too(log: DecisionLog) -> None:
    decision = decide_and_record(VIEWER, Act("no.such.action", THING), CONTEXT, log)
    assert decision.reason == Reason.UNKNOWN_ACTION
    (entry,) = log.chain.entries()
    assert json.loads(entry.outcome)["reason"] == "unknown_action"
    assert log.chain.verify().ok


# -- the code scan -------------------------------------------------------------------

# Names that belong to the registry and the approval seal alone.
PRIVATE = frozenset(
    {
        "_redeem",
        "_MINT",
        "_SEAL",
        "_ActionRegistry__handlers",
        "_ActionRegistry__live",
        "_ActionRegistry__table",
        "_Registered__function",
        "_Registered__registry",
        "__handlers",
        "__live",
        "__function",
        "__registry",
    }
)
# The module that implements perform, skipped by the scan.
IMPLEMENTS_PERFORM = POLICY / "registry.py"
# Per file: private names it may use, and the names of its own id tables.
ALLOWED_PRIVATE = {POLICY / "decide.py": {"_SEAL"}}
ID_TABLES = {
    POLICY / "derived.py": {"RULES"},
    POLICY / "catalogue.py": {"MEDIUM_OPEN_TO_AGENTS"},
}


def _docstrings(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def _name(func: ast.expr) -> str:
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else ""


def _decorator_calls(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            found.update(id(d) for d in node.decorator_list)
    return found


def _allowed_ids(tree: ast.AST, id_tables: set[str]) -> set[int]:
    """Action-id literals in a registration, an Act, a table row or an own id table."""
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _name(node.func)
            if name in ("handler", "Act") and node.args:
                ids.add(id(node.args[0]))
            if name == "Act":
                ids.update(id(k.value) for k in node.keywords if k.arg == "action_id")
            if name == "Action":  # a generated table row
                ids.update(id(n) for n in ast.walk(node))
        value: ast.expr | None = None
        names: list[str] = []
        if isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            value = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names, value = [node.target.id], node.value
        if value is not None and any(n in id_tables for n in names):
            ids.update(id(n) for n in ast.walk(value))
    return ids


def bypasses(
    source: str,
    filename: str,
    action_ids: frozenset[str],
    allowed_private: frozenset[str] = frozenset(),
    id_tables: frozenset[str] = frozenset(),
) -> list[str]:
    """Every way around the registry in one source file."""
    tree = ast.parse(source, filename)
    found = []
    allowed = _allowed_ids(tree, set(id_tables)) | _docstrings(tree)
    decorators = _decorator_calls(tree)
    private = PRIVATE - allowed_private
    for node in ast.walk(tree):
        where = f"{filename}:{getattr(node, 'lineno', 0)}"
        if isinstance(node, ast.Call):
            if _name(node.func) == "ActionRegistry":
                found.append(f"{where}: a second ActionRegistry")
            if _name(node.func) == "vars":
                found.append(f"{where}: vars() reaches into objects")
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "handler"
                and id(node) not in decorators
            ):
                found.append(f"{where}: .handler(...) used other than as a decorator")
        if isinstance(node, ast.Attribute):
            if node.attr in private or node.attr == "__dict__":
                found.append(f"{where}: reaches into the registry ({node.attr})")
            if node.attr == "handler":
                parent_calls = [
                    c for c in ast.walk(tree) if isinstance(c, ast.Call) and c.func is node
                ]
                if not parent_calls:
                    found.append(f"{where}: .handler taken without being called")
        if isinstance(node, ast.Name) and node.id in private:
            found.append(f"{where}: reaches into the registry ({node.id})")
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value in private:
                found.append(f"{where}: names a private part ({node.value!r})")
            if node.value in action_ids and id(node) not in allowed:
                found.append(f"{where}: names {node.value!r} outside a registration or an Act")
    return found


def test_no_code_goes_around_the_registry() -> None:
    """Covers every file under led/, the policy package too, except the one that performs."""
    action_ids = frozenset(TABLE)
    found = []
    scanned = 0
    for path in sorted(LED.rglob("*.py")):
        if path == IMPLEMENTS_PERFORM:
            continue
        scanned += path.is_relative_to(POLICY)
        found += bypasses(
            path.read_text(encoding="utf-8"),
            str(path.relative_to(LED)),
            action_ids,
            frozenset(ALLOWED_PRIVATE.get(path, set())),
            frozenset(ID_TABLES.get(path, set())),
        )
    assert scanned >= 8, "the policy package itself is scanned"
    assert found == []


def _scan(source: str) -> list[str]:
    return bypasses(source, "bad.py", frozenset(TABLE))


def test_the_scan_finds_a_second_registry_and_a_raw_mapping() -> None:
    bad = '''
"""A docstring may name thing.register."""
from led.common.policy.registry import ActionRegistry

mine = ActionRegistry()
handlers = {"thing.register": lambda body: body}
'''
    found = _scan(bad)
    assert any("a second ActionRegistry" in f for f in found)
    assert any("names 'thing.register'" in f for f in found)
    assert len(found) == 2, found


def test_the_scan_finds_the_alias_then_register_trick() -> None:
    bad = """
from led.common.policy.registry import REGISTRY

def raw(act, ticket):
    return {}

REGISTRY.handler("thing.register")(raw)
register = REGISTRY.handler
register("thing.retire")(raw)
raw(None, None)
"""
    found = _scan(bad)
    assert any("other than as a decorator" in f for f in found), found
    assert any(".handler taken without being called" in f for f in found), found


def test_the_scan_finds_getattr_on_the_private_dict() -> None:
    bad = """
from led.common.policy.registry import REGISTRY

handlers = getattr(REGISTRY, "_ActionRegistry__handlers")
function = getattr(handlers["x"], "_Registered__function")
state = vars(REGISTRY)
raw = REGISTRY.__dict__
"""
    found = _scan(bad)
    assert any("'_ActionRegistry__handlers'" in f for f in found), found
    assert any("'_Registered__function'" in f for f in found), found
    assert any("vars()" in f for f in found), found
    assert any("__dict__" in f for f in found), found


def test_the_scan_finds_an_unregistered_handler() -> None:
    bad = """
from led.common.protocol import Worker

def retire_thing(body):
    return {}

worker = Worker(journal, {"thing.retire": retire_thing}, allowed_uids=(1000,))
"""
    found = _scan(bad)
    assert found == ["bad.py:7: names 'thing.retire' outside a registration or an Act"]


def test_the_scan_finds_a_forged_ticket_or_approval() -> None:
    bad = """
from led.common.policy.registry import Ticket, _MINT
from led.common.policy.decide import Approval, _SEAL

ticket = Ticket(_MINT, act, decision)
approval = Approval(_SEAL, request, "person:x", when)
"""
    found = _scan(bad)
    assert sum("_MINT" in f for f in found) >= 1, found
    assert sum("_SEAL" in f for f in found) >= 1, found


def test_the_scan_accepts_a_registration_and_an_act() -> None:
    good = """
from led.common.policy.decide import Act, Target
from led.common.policy.registry import REGISTRY

@REGISTRY.handler("thing.register")
def register_thing(act, ticket):
    return {}

def request(target):
    return Act("thing.register", target), Act(action_id="thing.retire", target=target)
"""
    assert _scan(good) == []
