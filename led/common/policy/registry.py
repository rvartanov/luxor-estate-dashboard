"""The one entry point for action handlers.

A handler is the code that performs one catalogue action. It is registered
with ``@REGISTRY.handler("<action id>")`` and from then on can run only
through :meth:`ActionRegistry.perform`, which calls the policy function and
writes the decision to the audit chain first. Calling the registered handler
directly raises :class:`PolicyBypassError`, so a bypass fails loudly instead
of working quietly. A test scans the code for the other ways around it.

There is one registry, :data:`REGISTRY`. Registering an id that is not in the
policy table, or registering one twice, fails at import time.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from led.common.audit import AuditChain
from led.common.policy.decide import (
    TABLE,
    Act,
    Actor,
    Context,
    Decision,
    Outcome,
    Reason,
    decide,
)
from led.common.policy.model import Action
from led.common.policy.record import record

Result = Mapping[str, object]
HandlerFunction = Callable[[Act], Result]


class PolicyBypassError(RuntimeError):
    """A handler was called without going through the policy function."""


class RegistrationError(ValueError):
    """A handler was registered for an unknown action, or twice."""


class Registered:
    """A registered handler. It cannot be called directly."""

    def __init__(self, action_id: str, function: HandlerFunction) -> None:
        self.action_id = action_id
        self._function = function

    def __call__(self, *args: object, **kwargs: object) -> Result:
        raise PolicyBypassError(
            f"{self.action_id} runs only through REGISTRY.perform, after the policy decided"
        )

    def _run(self, act: Act) -> Result:
        return self._function(act)


@dataclass(frozen=True)
class Performed:
    decision: Decision
    result: Result | None = None


class ActionRegistry:
    def __init__(self, table: Mapping[str, Action] = TABLE) -> None:
        self._table = table
        self._handlers: dict[str, Registered] = {}

    def handler(self, action_id: str) -> Callable[[HandlerFunction], Registered]:
        """Register the handler of one catalogue action."""
        if action_id not in self._table:
            raise RegistrationError(f"{action_id!r} is not in the policy table")
        if action_id in self._handlers:
            raise RegistrationError(f"{action_id!r} already has a handler")

        def register(function: HandlerFunction) -> Registered:
            if action_id in self._handlers:
                raise RegistrationError(f"{action_id!r} already has a handler")
            registered = Registered(action_id, function)
            self._handlers[action_id] = registered
            return registered

        return register

    def registered(self) -> frozenset[str]:
        return frozenset(self._handlers)

    def perform(self, actor: Actor, act: Act, context: Context, chain: AuditChain) -> Performed:
        """Decide, write the decision to the audit chain, and run the handler if allowed."""
        decision = decide(actor, act, context)
        handler = self._handlers.get(act.action_id)
        if decision.outcome == Outcome.ALLOW and handler is None:
            decision = Decision(
                Outcome.REFUSE, act.action_id, Reason.NOT_AVAILABLE, decision.action_class
            )
        record(chain, actor, act, decision)
        if decision.outcome != Outcome.ALLOW or handler is None:
            return Performed(decision)
        return Performed(decision, handler._run(act))


REGISTRY = ActionRegistry()
