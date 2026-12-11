"""An independent check that the policy table says what actions.yaml says.

This test reads the catalogue with plain ``yaml.safe_load`` and imports neither
the generator nor the validator: only the generated table itself. So a fault
in the generator cannot hide a difference between the two.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped,unused-ignore]

from led.common.policy.table import ACTIONS, NOT_OFFERED

SOURCE = Path(__file__).resolve().parent.parent / "docs" / "design" / "policy" / "actions.yaml"
ACTORS = ("person_owner", "person_operator", "person_viewer", "token_agent", "concierge")


def _load() -> dict[str, Any]:
    data = yaml.safe_load(SOURCE.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


DATA = _load()
ROWS = {row["id"]: row for row in DATA["actions"]}
TABLE = {action.id: action for action in ACTIONS}


def test_the_same_actions_in_the_same_order() -> None:
    assert [row["id"] for row in DATA["actions"]] == [a.id for a in ACTIONS]
    assert len(ROWS) == len(DATA["actions"]) == 226


def test_the_same_not_offered_entries() -> None:
    assert [(n["what"], n["reason"]) for n in DATA["not_offered"]] == [
        (n.what, n.reason) for n in NOT_OFFERED
    ]


@pytest.mark.parametrize("action_id", list(ROWS))
def test_a_row_matches_the_table(action_id: str) -> None:
    row, action = ROWS[action_id], TABLE[action_id]
    for actor in ACTORS:
        assert getattr(action.who, actor).value == row["who"][actor], actor
    executors = row["executor"] if isinstance(row["executor"], list) else [row["executor"]]
    assert {
        "module": action.module,
        "domain": action.domain,
        "kind": action.kind,
        "summary": action.summary,
        "effects": list(action.effects),
        "class": action.action_class.value,
        "derived_from": action.derived_from,
        "reversible": "yes" if action.reversible else "no",
        "undo": action.undo,
        "executor": list(action.executor),
        "scope": action.scope or "none",
        "approval_binds_to": action.approval_binds_to.value,
        "phase": action.phase,
        "source": action.source,
        "channel": action.channel.value if action.channel else None,
        "space_bound": action.space_bound,
        "open_question": action.open_question,
    } == {
        "module": row["module"],
        "domain": row["domain"],
        "kind": row["kind"],
        "summary": row["summary"],
        "effects": row["effects"],
        "class": row["class"],
        "derived_from": row.get("derived_from"),
        "reversible": row["reversible"],
        "undo": row.get("undo"),
        "executor": executors,
        "scope": row["scope"],
        "approval_binds_to": row["approval_binds_to"],
        "phase": str(row["phase"]),
        "source": row["source"],
        "channel": row.get("channel"),
        "space_bound": row.get("space_bound", False),
        "open_question": row.get("open_question"),
    }
