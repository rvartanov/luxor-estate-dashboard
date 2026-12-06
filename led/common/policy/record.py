"""Writing policy decisions to the audit chain.

Every decision, allowed or refused, can be written with :func:`record`; the
registry writes each one it makes (02 Audit: "every permission refusal, every
action with its digest and outcome"). The entry holds the actor, the action,
the target and a compact JSON outcome with the decision, the reason code, the
class and the digest. It never holds parameter values: those may be personal.

For a ``not_found`` refusal the target id is written as a keyed hash, so the
log does not tell a reader of the log which hidden thing someone probed for,
while the owner of the key can still match repeated probes.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass

from led.common.audit import AuditChain, Entry
from led.common.policy.decide import Act, Actor, Context, Decision, Reason, decide

OUTCOME_FORMAT = "led-decision-1"
MIN_KEY_BYTES = 32


@dataclass(frozen=True)
class DecisionLog:
    """Where decisions go: an audit chain, and the key for hiding probed target ids."""

    chain: AuditChain
    target_key: bytes

    def __post_init__(self) -> None:
        if not isinstance(self.target_key, bytes) or len(self.target_key) < MIN_KEY_BYTES:
            raise ValueError(f"the target key must be at least {MIN_KEY_BYTES} bytes")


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


def target_text(log: DecisionLog, act: Act, decision: Decision) -> str:
    """The target as written to the log: hidden behind a keyed hash for not_found."""
    if decision.reason != Reason.NOT_FOUND:
        return act.target.ref
    mac = hmac.new(log.target_key, act.target.id.encode("utf-8"), hashlib.sha256)
    return f"{act.target.kind}:keyed:{mac.hexdigest()[:32]}"


def record(log: DecisionLog, actor: Actor, act: Act, decision: Decision) -> Entry:
    """Append one decision to the audit chain."""
    ref = getattr(actor, "ref", None)
    who = ref if isinstance(ref, str) and ref else "unknown-actor"
    return log.chain.append(
        who, act.action_id, target_text(log, act, decision), outcome_text(decision)
    )


def decide_and_record(actor: Actor, act: Act, context: Context, log: DecisionLog) -> Decision:
    """Decide and write the decision to the audit chain before returning it."""
    decision = decide(actor, act, context)
    record(log, actor, act, decision)
    return decision
