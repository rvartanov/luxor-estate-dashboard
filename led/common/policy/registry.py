"""The one entry point for action handlers.

A handler is the code that performs one catalogue action. It is registered
with ``@REGISTRY.handler("<action id>")``, as a decorator only, and from then
on runs only through :meth:`ActionRegistry.perform`. ``perform`` calls the
policy function, writes the decision to the audit chain, uses up an approval
if one was needed, and only then mints a :class:`Ticket` for this one act and
calls the handler with it. A call without a live ticket for the same act
raises :class:`PolicyBypassError`, and a ticket works once. A test scans the
code for the other ways around it.

There is one registry, :data:`REGISTRY`. Registering an id that is not in the
policy table, or registering one twice, fails at import time.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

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
from led.common.policy.record import DecisionLog, record

Result = Mapping[str, object]

_MINT = object()


class PolicyBypassError(RuntimeError):
    """A handler was called without going through the policy function."""


class RegistrationError(ValueError):
    """A handler was registered for an unknown action, or twice."""


class Ticket:
    """Proof that ``perform`` decided to run this act now. Made only by ``perform``."""

    __slots__ = ("act", "decision")

    act: Act
    decision: Decision

    def __init__(self, mint: object, act: Act, decision: Decision) -> None:
        if mint is not _MINT:
            raise TypeError("a Ticket is made only by ActionRegistry.perform")
        object.__setattr__(self, "act", act)
        object.__setattr__(self, "decision", decision)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("a Ticket cannot be changed")


HandlerFunction = Callable[[Act, Ticket], Result]


class Registered:
    """A registered handler. It runs only with a live ticket for the same act."""

    def __init__(self, action_id: str, function: HandlerFunction, registry: ActionRegistry):
        self.action_id = action_id
        self.__function = function
        self.__registry = registry

    def __call__(self, act: Act, ticket: Ticket) -> Result:
        if not self.__registry._redeem(ticket, act, self.action_id):
            raise PolicyBypassError(
                f"{self.action_id} runs only through REGISTRY.perform, after the policy decided"
            )
        return self.__function(act, ticket)


@dataclass(frozen=True)
class Performed:
    decision: Decision
    result: Result | None = None


class ActionRegistry:
    def __init__(self, table: Mapping[str, Action] = TABLE) -> None:
        self.__table = table
        self.__handlers: dict[str, Registered] = {}
        self.__live: set[int] = set()

    def handler(self, action_id: str) -> Callable[[HandlerFunction], Registered]:
        """Register the handler of one catalogue action. Use it only as a decorator."""
        if action_id not in self.__table:
            raise RegistrationError(f"{action_id!r} is not in the policy table")
        if action_id in self.__handlers:
            raise RegistrationError(f"{action_id!r} already has a handler")

        def register(function: HandlerFunction) -> Registered:
            if action_id in self.__handlers:
                raise RegistrationError(f"{action_id!r} already has a handler")
            registered = Registered(action_id, function, self)
            self.__handlers[action_id] = registered
            return registered

        return register

    def registered(self) -> frozenset[str]:
        return frozenset(self.__handlers)

    def _redeem(self, ticket: object, act: Act, action_id: str) -> bool:
        """Use up a live ticket for exactly this act. False for anything else."""
        if type(ticket) is not Ticket or id(ticket) not in self.__live:
            return False
        if ticket.act != act or act.action_id != action_id or not ticket.decision.allowed:
            return False
        self.__live.discard(id(ticket))
        return True

    @staticmethod
    def __use_approval(context: Context, decision: Decision) -> bool:
        """Write the approval's use to the ledger; False when it was used before."""
        ledger, request_id, digest = context.ledger, decision.approval_request_id, decision.digest
        if ledger is None or request_id is None or digest is None:
            return False
        return ledger.consume(request_id, digest)

    def perform(self, actor: Actor, act: Act, context: Context, log: DecisionLog) -> Performed:
        """Decide, write the decision to the audit chain, and run the handler if allowed."""
        decision = decide(actor, act, context)
        handler = self.__handlers.get(act.action_id)
        if decision.outcome == Outcome.ALLOW and handler is None:
            decision = Decision(
                Outcome.REFUSE, act.action_id, Reason.NOT_AVAILABLE, decision.action_class
            )
        if decision.reason == Reason.APPROVED and not self.__use_approval(context, decision):
            decision = Decision(
                Outcome.REFUSE, act.action_id, Reason.APPROVAL_USED, decision.action_class
            )
        record(log, actor, act, decision)
        if decision.outcome != Outcome.ALLOW or handler is None:
            return Performed(decision)
        ticket = Ticket(_MINT, act, decision)
        self.__live.add(id(ticket))
        try:
            return Performed(decision, handler(act, ticket))
        finally:
            self.__live.discard(id(ticket))


REGISTRY = ActionRegistry()
