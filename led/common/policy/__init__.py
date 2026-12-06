"""The policy: the action catalogue as a generated table, and the one policy function.

- :mod:`led.common.policy.decide`: :func:`~led.common.policy.decide.decide`, actors, acts,
  decisions and approvals.
- :mod:`led.common.policy.registry`: the one entry point for action handlers.
- :mod:`led.common.policy.record`: decisions written to the audit chain.
- :mod:`led.common.policy.table`: generated from ``docs/design/policy/actions.yaml`` by
  :mod:`led.common.policy.generate`; never edited by hand.

This package imports nothing on its own, so the generator still runs when the
table is out of date.
"""
