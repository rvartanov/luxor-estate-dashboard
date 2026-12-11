"""The generator: strict validation of the catalogue, and a table that matches it."""

from __future__ import annotations

import copy
import hashlib
import re
from pathlib import Path
from typing import Any

import pytest

from led.common.policy import generate, table
from led.common.policy.catalogue import MEDIUM_OPEN_TO_AGENTS, CatalogueError, validate
from led.common.policy.derived import RULES

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / generate.SOURCE
TARGET = ROOT / generate.TARGET


@pytest.fixture(scope="module")
def parsed() -> dict[str, Any]:
    data = generate.load_yaml(SOURCE.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _row(data: dict[str, Any], action_id: str) -> dict[str, Any]:
    row: dict[str, Any] = next(r for r in data["actions"] if r["id"] == action_id)
    return row


def _problems(data: object, rules: set[str] | None = None) -> list[str]:
    with pytest.raises(CatalogueError) as caught:
        validate(data, derived_rules=set(RULES) if rules is None else rules)
    return caught.value.problems


def test_the_committed_table_matches_a_fresh_generation() -> None:
    fresh = generate.generate(SOURCE.read_text(encoding="utf-8"))
    assert TARGET.read_text(encoding="utf-8") == fresh, (
        "the policy table is out of date: run uv run python -m led.common.policy.generate"
    )


def test_the_table_names_its_source_and_digest() -> None:
    digest = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    header = TARGET.read_text(encoding="utf-8").splitlines()[:2]
    assert "docs/design/policy/actions.yaml" in header[0]
    assert header[1] == f"# Source SHA-256: {digest}"
    assert digest == table.SOURCE_SHA256


def test_the_catalogue_is_valid(parsed: dict[str, Any]) -> None:
    actions, not_offered = validate(parsed, derived_rules=set(RULES))
    assert len(actions) == len(table.ACTIONS) == 226
    assert len(not_offered) == len(table.NOT_OFFERED)


def test_check_mode_fails_on_a_stale_table_and_writing_fixes_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / generate.SOURCE).parent.mkdir(parents=True)
    (tmp_path / generate.TARGET).parent.mkdir(parents=True)
    (tmp_path / generate.SOURCE).write_bytes(SOURCE.read_bytes())
    (tmp_path / generate.TARGET).write_text("# stale\n", encoding="utf-8")
    assert generate.main(["--check", "--root", str(tmp_path)]) == 1
    assert generate.main(["--root", str(tmp_path)]) == 0
    assert generate.main(["--check", "--root", str(tmp_path)]) == 0
    assert (tmp_path / generate.TARGET).read_text(encoding="utf-8") == TARGET.read_text(
        encoding="utf-8"
    )
    capsys.readouterr()


def test_an_invalid_catalogue_stops_the_generator(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / generate.SOURCE).parent.mkdir(parents=True)
    text = SOURCE.read_text(encoding="utf-8").replace("class: low", "class: lowish", 1)
    (tmp_path / generate.SOURCE).write_text(text, encoding="utf-8")
    assert generate.main(["--root", str(tmp_path)]) == 2
    assert "unknown class 'lowish'" in capsys.readouterr().err
    assert not (tmp_path / generate.TARGET).exists()


# -- strict validation -------------------------------------------------------------


def test_an_unknown_field_is_refused(parsed: dict[str, Any]) -> None:
    data = copy.deepcopy(parsed)
    _row(data, "estate.rename")["colour"] = "blue"
    assert any("estate.rename: unknown field 'colour'" in p for p in _problems(data))


def test_an_unknown_top_level_field_is_refused(parsed: dict[str, Any]) -> None:
    data = copy.deepcopy(parsed)
    data["extras"] = []
    assert "unknown top-level field 'extras'" in _problems(data)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("class", "huge", "unknown class 'huge'"),
        ("module", "elsewhere", "unknown module 'elsewhere'"),
        ("domain", "garden", "unknown domain 'garden'"),
        ("effects", ["teleports"], "unknown effect 'teleports'"),
        ("executor", "led-somewhere", "unknown executor 'led-somewhere'"),
        ("approval_binds_to", "a_promise", "unknown approval_binds_to 'a_promise'"),
        ("phase", 9, "unknown phase '9'"),
        ("channel", "fax", "unknown channel 'fax'"),
        ("reversible", True, "reversible must be the text 'yes' or 'no'"),
        ("scope", "everything", "unknown scope 'everything'"),
    ],
)
def test_an_unknown_value_is_refused(
    parsed: dict[str, Any], field: str, value: object, message: str
) -> None:
    data = copy.deepcopy(parsed)
    _row(data, "estate.rename")[field] = value
    assert any(message in p for p in _problems(data)), _problems(data)


def test_an_unknown_permission_or_actor_is_refused(parsed: dict[str, Any]) -> None:
    data = copy.deepcopy(parsed)
    who = _row(data, "estate.rename")["who"]
    who["person_viewer"] = "maybe"
    who["person_guest"] = "allowed"
    problems = _problems(data)
    assert any("unknown permission 'maybe'" in p for p in problems)
    assert any("unknown actor 'person_guest'" in p for p in problems)


def test_a_duplicate_id_is_refused(parsed: dict[str, Any]) -> None:
    data = copy.deepcopy(parsed)
    data["actions"].append(copy.deepcopy(_row(data, "estate.rename")))
    assert any("duplicate id 'estate.rename'" in p for p in _problems(data))


def test_a_duplicate_yaml_key_is_refused() -> None:
    text = "actions:\n  - id: a.b\n    id: a.c\nnot_offered: []\n"
    with pytest.raises(CatalogueError, match="duplicate key 'id'"):
        generate.load_yaml(text)


def test_an_irreversible_action_must_be_high(parsed: dict[str, Any]) -> None:
    data = copy.deepcopy(parsed)
    row = _row(data, "estate.rename")
    row["reversible"] = "no"
    del row["undo"]
    assert any("estate.rename: an irreversible action must be high" in p for p in _problems(data))


@pytest.mark.parametrize(
    ("actor", "value"), [("token_agent", "needs_approval"), ("concierge", "draft_only")]
)
def test_a_high_action_is_never_open_to_a_token_or_the_concierge(
    parsed: dict[str, Any], actor: str, value: str
) -> None:
    data = copy.deepcopy(parsed)
    row = _row(data, "module.register")
    assert row["class"] == "high"
    row["who"][actor] = value
    row["scope"] = "actions:run:module.register"
    expected = f"module.register: a high action is never open to {actor}"
    assert expected in "\n".join(_problems(data))


def test_a_class_below_its_effects_is_refused(parsed: dict[str, Any]) -> None:
    data = copy.deepcopy(parsed)
    _row(data, "estate.rename")["effects"] = ["deletes_data"]
    assert any("below its effects' floor high" in p for p in _problems(data))


def test_a_derived_action_without_a_rule_fails(parsed: dict[str, Any]) -> None:
    problems = _problems(parsed, set(RULES) - {"job.run_now"})
    assert problems == ["job.run_now: derived action without a rule in derived.py"]


def test_a_rule_without_a_derived_action_fails(parsed: dict[str, Any]) -> None:
    problems = _problems(parsed, set(RULES) | {"estate.rename"})
    assert problems == ["estate.rename: a derived rule for an action that is not derived"]


def test_a_token_scope_must_name_its_own_action(parsed: dict[str, Any]) -> None:
    data = copy.deepcopy(parsed)
    _row(data, "thing.register")["scope"] = "actions:run:thing.retire"
    assert any("must be actions:run:thing.register" in p for p in _problems(data))


def test_a_passkey_needs_something_to_bind_to(parsed: dict[str, Any]) -> None:
    data = copy.deepcopy(parsed)
    _row(data, "module.register")["approval_binds_to"] = "none"
    assert any("needs approval_binds_to other than none" in p for p in _problems(data))


def test_a_not_offered_entry_cannot_also_be_an_action(parsed: dict[str, Any]) -> None:
    data = copy.deepcopy(parsed)
    data["not_offered"].append({"what": "estate.rename", "reason": "example"})
    assert any("'estate.rename' is also an action" in p for p in _problems(data))


def test_every_problem_is_reported_at_once(parsed: dict[str, Any]) -> None:
    data = copy.deepcopy(parsed)
    _row(data, "estate.rename")["class"] = "huge"
    _row(data, "module.register")["kind"] = ""
    message = str(CatalogueError(_problems(data)))
    assert re.search(r"estate\.rename: unknown class", message)
    assert re.search(r"module\.register: kind must be a non-empty text", message)


@pytest.mark.parametrize("actor", ["token_agent", "concierge"])
def test_a_medium_act_open_to_an_agent_without_approval_is_refused(
    parsed: dict[str, Any], actor: str
) -> None:
    data = copy.deepcopy(parsed)
    row = _row(data, "thing.retire")
    assert row["class"] == "medium"
    row["who"][actor] = "allowed"
    expected = f"thing.retire: a medium action needs approval for {actor}"
    assert any(p.endswith(expected) for p in _problems(data))


def test_the_one_medium_exception_is_the_vault_write_grant(parsed: dict[str, Any]) -> None:
    assert set(MEDIUM_OPEN_TO_AGENTS) == {"vault.entry.put"}
    assert "standing approval" in MEDIUM_OPEN_TO_AGENTS["vault.entry.put"]
    data = copy.deepcopy(parsed)
    _row(data, "vault.entry.put")["who"]["token_agent"] = "needs_approval"
    assert "vault.entry.put: listed as a medium exception but it is not one" in _problems(data)
