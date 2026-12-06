"""Writing policy decisions to the audit chain.

Every decision, allowed or refused, can be written with :func:`record`; the
registry writes each one it makes (02 Audit: "every permission refusal, every
action with its digest and outcome"). The entry holds the actor, the action,
the target and a compact JSON outcome with the decision, the reason code, the
class and the digest. It never holds parameter values: those may be personal.
"""

from __future__ import annotations

import json

from led.common.audit import AuditChain, Entry
from led.common.policy.decide import Act, Actor, Context, Decision, decide

OUTCOME_FORMAT = "led-decision-1"


def outcome_text(decision: Decision) -> str:
    """The audit outcome of a decision, as compact JSON."""
    return json.dumps(
        {
            "format": OUTCOME_FORMAT,
            "decision": decision.outcome.value,
            "reason": decision.reason.value if decision.reason else None,
            "class": decision.action_class.value if decision.action_class else None,
            "digest": decision.digest,
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def record(chain: AuditChain, actor: Actor, act: Act, decision: Decision) -> Entry:
    """Append one decision to the audit chain."""
    return chain.append(actor.ref, act.action_id, act.target.ref, outcome_text(decision))


def decide_and_record(actor: Actor, act: Act, context: Context, chain: AuditChain) -> Decision:
    """Decide and write the decision to the audit chain before returning it."""
    decision = decide(actor, act, context)
    record(chain, actor, act, decision)
    return decision
