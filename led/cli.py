"""The ``led`` command.

Subcommands so far: ``led --version`` and ``led audit verify <path>``.
Messages come from the i18n catalogues; the language follows ``LED_LANG``,
then ``LC_ALL``, ``LC_MESSAGES`` and ``LANG``.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from led import __version__
from led.common import audit, i18n
from led.common.storage import StorageError

EXIT_OK = 0
EXIT_PROBLEMS = 1
EXIT_UNREADABLE = 2


def language_from_env(env: Mapping[str, str]) -> str:
    for name in ("LED_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        if env.get(name):
            return i18n.resolve_language(env[name])
    return i18n.DEFAULT_LANGUAGE


def build_parser(lang: str) -> argparse.ArgumentParser:
    def t(key: str) -> str:
        return i18n.translate(key, lang)

    parser = argparse.ArgumentParser(prog="led", description=t("cli.description"))
    parser.add_argument(
        "--version", action="version", version=f"led {__version__}", help=t("cli.help.version")
    )
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    audit_parser = commands.add_parser("audit", help=t("cli.help.audit"))
    audit_commands = audit_parser.add_subparsers(dest="audit_command", metavar="COMMAND")
    verify = audit_commands.add_parser("verify", help=t("cli.help.audit_verify"))
    verify.add_argument("path", type=Path, help=t("cli.help.audit_path"))
    verify.add_argument(
        "--checkpoint",
        type=Path,
        action="append",
        default=[],
        metavar="FILE",
        help=t("cli.help.checkpoint"),
    )
    verify.set_defaults(func=_audit_verify)
    return parser


def _load_checkpoints(paths: Sequence[Path]) -> list[audit.Checkpoint]:
    checkpoints: list[audit.Checkpoint] = []
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        items = data if isinstance(data, list) else [data]
        checkpoints.extend(audit.Checkpoint.from_json(item) for item in items)
    return checkpoints


def _audit_verify(args: argparse.Namespace, lang: str) -> int:
    def t(key: str, **params: object) -> str:
        return i18n.translate(key, lang, **params)

    try:
        checkpoints = _load_checkpoints(args.checkpoint)
    except (OSError, ValueError) as exc:
        path = getattr(exc, "filename", None) or ", ".join(map(str, args.checkpoint))
        print(t("cli.audit.verify.bad_checkpoint", path=path, reason=exc), file=sys.stderr)
        return EXIT_UNREADABLE
    try:
        result = audit.verify_file(args.path, checkpoints)
    except (OSError, sqlite3.Error, StorageError) as exc:
        print(t("cli.audit.verify.cannot_open", path=args.path, reason=exc), file=sys.stderr)
        return EXIT_UNREADABLE
    if result.ok:
        print(t("cli.audit.verify.ok", count=result.count, digest=result.head.digest))
        return EXIT_OK
    for problem in result.problems:
        print(t(f"audit.problem.{problem.kind}", seq=problem.seq))
    print(t("cli.audit.verify.failed", problems=len(result.problems)))
    return EXIT_PROBLEMS


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    lang = language_from_env(os.environ if env is None else env)
    parser = build_parser(lang)
    args = parser.parse_args(argv)
    func = getattr(args, "func", None)
    if func is None:
        parser.print_help()
        return EXIT_UNREADABLE
    result: int = func(args, lang)
    return result


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
