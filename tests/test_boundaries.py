"""Module boundaries: a top-level package may import only ``led.common`` and itself.

Files directly under ``led/`` (the command, ``__main__``) may import
``led.common`` and ``led`` itself only. ``led.common`` may import nothing but
itself. The test reads the syntax tree of every ``.py`` file under ``led/``,
so a lazy import inside a function is caught as well, and so is
``importlib.import_module`` or ``__import__`` with a literal name.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

LED = Path(__file__).resolve().parent.parent / "led"
ROOT = "led"
SHARED = "common"
EXPECTED_PACKAGES = {
    "gateway",
    "estate",
    "reception",
    "hub",
    "concierge",
    "vault",
    "proxy",
    "collector",
    "operator",
    "common",
    "design",
}


def _module_name(root: Path, file: Path) -> list[str]:
    parts = [ROOT, *file.relative_to(root).with_suffix("").parts]
    return parts[:-1] if parts[-1] == "__init__" else parts


def _owner(root: Path, file: Path) -> str | None:
    """The top-level package a file belongs to; None for files directly under led/."""
    relative = file.relative_to(root)
    return relative.parts[0] if len(relative.parts) > 1 else None


def _imported(tree: ast.AST, module: list[str], is_package: bool) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = module if is_package else module[:-1]
                base = base[: len(base) - (node.level - 1)] if node.level > 1 else base
                prefix = ".".join(base)
                name = f"{prefix}.{node.module}" if node.module else prefix
            else:
                name = node.module or ""
            if name == ROOT:
                # "from led import gateway" reaches into led.gateway
                found += [(node.lineno, f"{ROOT}.{alias.name}") for alias in node.names]
            else:
                found.append((node.lineno, name))
        elif isinstance(node, ast.Call):
            func = node.func
            dynamic = (isinstance(func, ast.Name) and func.id == "__import__") or (
                isinstance(func, ast.Attribute) and func.attr == "import_module"
            )
            if dynamic and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    found.append((node.lineno, arg.value))
                else:
                    found.append((node.lineno, "<dynamic import with a computed name>"))
    return found


def boundary_violations(root: Path) -> list[str]:
    """Every import under ``root`` that crosses a module boundary."""
    violations = []
    for file in sorted(root.rglob("*.py")):
        module = _module_name(root, file)
        owner = _owner(root, file)
        tree = ast.parse(file.read_text(encoding="utf-8"), filename=str(file))
        for line, name in _imported(tree, module, file.name == "__init__.py"):
            parts = name.split(".")
            if name.startswith("<"):
                violations.append(f"{file}:{line}: {name}")
                continue
            if parts[0] != ROOT:
                continue  # standard library or a third-party package
            target = parts[1] if len(parts) > 1 else None
            if target is None or (target.startswith("__") and target != "__main__"):
                continue  # the root package itself, such as led.__version__
            if owner is None:
                allowed = target in (SHARED, "__main__", "cli")
            elif owner == SHARED:
                allowed = target == SHARED
            else:
                allowed = target in (SHARED, owner)
            if not allowed:
                violations.append(f"{file}:{line}: {'.'.join(module)} imports {name}")
    return violations


def test_the_layout_has_the_packages_of_the_design() -> None:
    packages = {p.parent.name for p in LED.glob("*/__init__.py")}
    assert packages == EXPECTED_PACKAGES


def test_no_import_crosses_a_module_boundary() -> None:
    assert boundary_violations(LED) == []


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "led"
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


@pytest.mark.parametrize(
    "source",
    [
        "import led.vault\n",
        "import led.vault.store as store\n",
        "from led.vault import store\n",
        "from led import vault\n",
        "from led import common, vault\n",
        "from ...vault import store\n",
        "from ... import vault\n",
        "def later():\n    from led.vault.store import key\n",
        "import importlib\nimportlib.import_module('led.vault')\n",
        "__import__('led.vault.store')\n",
        "import importlib\nname = 'led.' + 'vault'\nimportlib.import_module(name)\n",
    ],
)
def test_an_import_across_a_boundary_fails(tmp_path: Path, source: str) -> None:
    root = _tree(
        tmp_path,
        {
            "__init__.py": "",
            "gateway/__init__.py": "",
            "gateway/web/__init__.py": "",
            "gateway/web/page.py": source,
            "vault/__init__.py": "",
            "vault/store.py": "",
        },
    )
    violations = boundary_violations(root)
    assert len(violations) == 1, violations
    assert "page.py" in violations[0]


def test_common_may_not_import_any_other_package(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {"common/__init__.py": "", "common/x.py": "from led.gateway import app\n"},
    )
    assert len(boundary_violations(root)) == 1


@pytest.mark.parametrize(
    "source",
    [
        "import json\nimport sqlite3\n",
        "from led.common import audit\n",
        "from led.common.storage import Store\n",
        "from led.gateway import web\n",
        "from . import web\n",
        "from .web import page\n",
        "from ..common import i18n\n",
    ],
)
def test_imports_of_common_and_the_own_package_pass(tmp_path: Path, source: str) -> None:
    root = _tree(
        tmp_path,
        {
            "__init__.py": "",
            "common/__init__.py": "",
            "gateway/__init__.py": "",
            "gateway/web/__init__.py": "",
            "gateway/app.py": source,
        },
    )
    assert boundary_violations(root) == []
