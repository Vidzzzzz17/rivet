"""Command-line interface and interactive REPL for Rivet."""

from __future__ import annotations

import argparse
from dataclasses import fields, is_dataclass
import os
import sys
from typing import Any, List, Optional, Sequence

from . import __version__, check_source, run_source
from .errors import RivetError
from .interpreter import Interpreter
from .lexer import Lexer
from .parser import Parser
from .runtime import format_value
from .tokens import TokenType


_BLOCK_OPENERS = {TokenType.FN, TokenType.IF, TokenType.WHILE, TokenType.FOR}


def _needs_more_input(buffer: str) -> bool:
    """Return True if the REPL buffer has unclosed blocks or delimiters."""
    try:
        tokens = Lexer(buffer, "<repl>").tokenize()
    except RivetError:
        return False
    depth = 0
    for tok in tokens:
        if tok.type in _BLOCK_OPENERS:
            depth += 1
        elif tok.type == TokenType.END:
            depth = max(0, depth - 1)
        elif tok.type in (TokenType.LPAREN, TokenType.LBRACKET, TokenType.LBRACE):
            depth += 1
        elif tok.type in (TokenType.RPAREN, TokenType.RBRACKET, TokenType.RBRACE):
            depth = max(0, depth - 1)
    return depth > 0


def _format_ast(node: Any, indent: int = 0) -> str:
    pad = "  " * indent
    if is_dataclass(node) and not isinstance(node, type):
        cls_name = type(node).__name__
        items = []
        for f in fields(node):
            if f.name == "span":
                continue
            val = getattr(node, f.name)
            items.append(f"{pad}  {f.name}={_format_ast(val, indent + 1).lstrip()}")
        if not items:
            return f"{cls_name}()"
        return f"{cls_name}(\n" + "\n".join(items) + f"\n{pad})"
    if isinstance(node, list):
        if not node:
            return "[]"
        inner = "\n".join(f"{pad}  {_format_ast(item, indent + 1)}" for item in node)
        return "[\n" + inner + f"\n{pad}]"
    if isinstance(node, tuple):
        inner = ", ".join(_format_ast(item, indent + 1) for item in node)
        return f"({inner})"
    return repr(node)


def _read_file(path: str) -> Optional[str]:
    if not os.path.isfile(path):
        print(f"Error: file not found: {path}", file=sys.stderr)
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read()
    except OSError as exc:
        print(f"Error: could not read {path}: {exc}", file=sys.stderr)
        return None


def cmd_run(path: str) -> int:
    source = _read_file(path)
    if source is None:
        return 1
    try:
        run_source(source, filename=path)
    except RivetError as exc:
        print(exc.format(), file=sys.stderr)
        return 1
    return 0


def cmd_check(path: str) -> int:
    source = _read_file(path)
    if source is None:
        return 1
    issues = check_source(source, filename=path)
    if not issues:
        print(f"OK: {path} (0 issues)")
        return 0
    for issue in issues:
        print(issue.format(), file=sys.stderr)
        print(file=sys.stderr)
    print(f"Found {len(issues)} issue(s) in {path}.", file=sys.stderr)
    return 1


def cmd_ast(path: str) -> int:
    source = _read_file(path)
    if source is None:
        return 1
    try:
        tokens = Lexer(source, path).tokenize()
        program = Parser(tokens, source, path).parse()
    except RivetError as exc:
        print(exc.format(), file=sys.stderr)
        return 1
    print(_format_ast(program))
    return 0


def cmd_tokens(path: str) -> int:
    source = _read_file(path)
    if source is None:
        return 1
    try:
        tokens = Lexer(source, path).tokenize()
    except RivetError as exc:
        print(exc.format(), file=sys.stderr)
        return 1
    for tok in tokens:
        loc = f"{tok.span.line}:{tok.span.col}"
        print(f"{loc:<8} {tok!r}")
    return 0


def cmd_repl() -> int:
    print(f'Rivet {__version__} — "Easier than Python, fastened by proof."')
    print("Type :help for commands, :exit to quit.\n")
    interp = Interpreter()
    buffer_lines: List[str] = []

    while True:
        prompt = "... " if buffer_lines else "rvt> "
        try:
            line = input(prompt)
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not buffer_lines:
            stripped = line.strip()
            if stripped in (":exit", ":quit"):
                break
            if stripped == ":help":
                print("Commands:")
                print("  :help   Show this help message")
                print("  :vars   List user-defined variables")
                print("  :clear  Reset the interpreter environment")
                print("  :exit   Exit the REPL")
                continue
            if stripped == ":vars":
                from .runtime import RivetBuiltin

                user_vars = {
                    k: v
                    for k, v in interp.globals.values.items()
                    if not isinstance(v, RivetBuiltin)
                }
                if not user_vars:
                    print("(no variables defined)")
                else:
                    for k, v in user_vars.items():
                        print(f"  {k} = {format_value(v, repr_strings=True)}")
                continue
            if stripped == ":clear":
                interp = Interpreter()
                print("Environment reset.")
                continue
            if not stripped:
                continue

        buffer_lines.append(line)
        source = "\n".join(buffer_lines)
        if _needs_more_input(source):
            continue

        buffer_lines.clear()
        try:
            tokens = Lexer(source, "<repl>").tokenize()
            program = Parser(tokens, source, "<repl>").parse()
            result = interp.execute(program, source=source, filename="<repl>")
            if result is not None:
                print(format_value(result, repr_strings=True))
        except RivetError as exc:
            print(exc.format(), file=sys.stderr)

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rivet",
        description="Rivet programming language interpreter & contract checker.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"Rivet {__version__}",
    )
    sub = parser.add_subparsers(dest="command")

    p_run = sub.add_parser("run", help="Execute a .rvt file")
    p_run.add_argument("file", help="Path to the .rvt file")

    p_check = sub.add_parser("check", help="Run static & constant-contract checks")
    p_check.add_argument("file", help="Path to the .rvt file")

    p_ast = sub.add_parser("ast", help="Print the parsed AST of a .rvt file")
    p_ast.add_argument("file", help="Path to the .rvt file")

    p_tok = sub.add_parser("tokens", help="Print the token stream of a .rvt file")
    p_tok.add_argument("file", help="Path to the .rvt file")

    sub.add_parser("repl", help="Start the interactive Rivet REPL")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args_list = list(argv if argv is not None else sys.argv[1:])

    if not args_list:
        return cmd_repl()

    # Shorthand: `rivet path/to/file.rvt` runs the file directly.
    known = {"run", "check", "ast", "tokens", "repl", "-h", "--help", "--version"}
    if args_list[0] not in known and not args_list[0].startswith("-"):
        return cmd_run(args_list[0])

    parser = build_parser()
    args = parser.parse_args(args_list)

    if args.command == "run":
        return cmd_run(args.file)
    if args.command == "check":
        return cmd_check(args.file)
    if args.command == "ast":
        return cmd_ast(args.file)
    if args.command == "tokens":
        return cmd_tokens(args.file)
    if args.command == "repl":
        return cmd_repl()
    return cmd_repl()
