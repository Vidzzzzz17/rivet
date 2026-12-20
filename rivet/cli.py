"""Command-line interface, bytecode disassembler, formatter, test runner, and REPL for Rivet."""

from __future__ import annotations

import argparse
from dataclasses import fields, is_dataclass
import os
import sys
from typing import Any, List, Optional, Sequence

from . import __version__, check_source, compile_source, run_source
from .bytecode import disassemble
from .errors import RivetError
from .formatter import format_source
from .interpreter import Interpreter
from .lexer import Lexer
from .parser import Parser
from .runtime import RivetBuiltin, format_value
from .tokens import TokenType
from .vm import CompiledFunction, VirtualMachine


_BLOCK_OPENERS = {
    TokenType.FN,
    TokenType.IF,
    TokenType.WHILE,
    TokenType.FOR,
    TokenType.STRUCT,
    TokenType.TRY,
}


def _needs_more_input(buffer: str) -> bool:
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


def cmd_run(path: str, *, engine: str = "vm") -> int:
    source = _read_file(path)
    if source is None:
        return 1
    try:
        run_source(source, filename=path, engine=engine)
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


def cmd_dis(path: str) -> int:
    source = _read_file(path)
    if source is None:
        return 1
    try:
        code = compile_source(source, filename=path)
    except RivetError as exc:
        print(exc.format(), file=sys.stderr)
        return 1
    print(disassemble(code))
    return 0


def cmd_fmt(path: str, *, write: bool = False) -> int:
    source = _read_file(path)
    if source is None:
        return 1
    formatted = format_source(source)
    if write:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(formatted)
        print(f"Formatted {path}")
    else:
        print(formatted, end="")
    return 0


def cmd_test(target: str = ".", *, engine: str = "vm") -> int:
    files: List[str] = []
    if os.path.isfile(target):
        files.append(target)
    elif os.path.isdir(target):
        for root, _, names in os.walk(target):
            for name in sorted(names):
                if name.startswith("test_") and name.endswith(".rvt"):
                    files.append(os.path.join(root, name))
    else:
        print(f"Error: path not found: {target}", file=sys.stderr)
        return 1

    if not files:
        print(f"No test_*.rvt files found in {target}")
        return 0

    passed = 0
    failed = 0
    for path in files:
        source = _read_file(path)
        if source is None:
            failed += 1
            continue
        try:
            _, rt = run_source(source, filename=path, engine=engine)
            test_fns = [
                (k, v)
                for k, v in rt.globals.values.items()
                if k.startswith("test_") and isinstance(v, (CompiledFunction,))
            ]
            if not test_fns:
                # For interp mode or script-style tests, passing execution counts as pass.
                print(f"PASS {path}")
                passed += 1
                continue
            for name, fn in test_fns:
                try:
                    rt._call(fn, [], fn.code.instructions[0].span if fn.code.instructions else None)
                    print(f"PASS {path}::{name}")
                    passed += 1
                except RivetError as exc:
                    print(f"FAIL {path}::{name}", file=sys.stderr)
                    print(exc.format(), file=sys.stderr)
                    failed += 1
        except RivetError as exc:
            print(f"FAIL {path}", file=sys.stderr)
            print(exc.format(), file=sys.stderr)
            failed += 1

    print(f"\nRivet tests: {passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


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


def cmd_repl(*, engine: str = "vm") -> int:
    print(f'Rivet {__version__} ({engine} engine) — "Easier than Python, fastened by proof."')
    print("Type :help for commands, :exit to quit.\n")
    rt: Any = VirtualMachine() if engine == "vm" else Interpreter()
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
                print("  :help           Show this help message")
                print("  :vars           List user-defined variables")
                print("  :dis <expr>     Disassemble bytecode for an expression/snippet")
                print("  :check <expr>   Statically check a snippet")
                print("  :engine vm|ast  Switch execution engine (resets state)")
                print("  :clear          Reset the runtime environment")
                print("  :exit           Exit the REPL")
                continue
            if stripped == ":vars":
                user_vars = {
                    k: v
                    for k, v in rt.globals.values.items()
                    if not isinstance(v, RivetBuiltin)
                }
                if not user_vars:
                    print("(no variables defined)")
                else:
                    for k, v in user_vars.items():
                        print(f"  {k} = {format_value(v, repr_strings=True)}")
                continue
            if stripped.startswith(":dis "):
                snippet = stripped[5:]
                try:
                    print(disassemble(compile_source(snippet, filename="<repl>")))
                except RivetError as exc:
                    print(exc.format(), file=sys.stderr)
                continue
            if stripped.startswith(":check "):
                snippet = stripped[7:]
                issues = check_source(snippet, filename="<repl>")
                if not issues:
                    print("OK (0 issues)")
                else:
                    for issue in issues:
                        print(issue.format(), file=sys.stderr)
                continue
            if stripped.startswith(":engine "):
                choice = stripped[8:].strip()
                if choice in ("vm", "interp", "ast"):
                    engine = "interp" if choice == "ast" else choice
                    rt = VirtualMachine() if engine == "vm" else Interpreter()
                    print(f"Switched to {engine} engine (environment reset).")
                else:
                    print("Usage: :engine vm|interp")
                continue
            if stripped == ":clear":
                rt = VirtualMachine() if engine == "vm" else Interpreter()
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
            result, rt = run_source(source, filename="<repl>", engine=engine, interpreter=rt)
            if result is not None:
                print(format_value(result, repr_strings=True))
        except RivetError as exc:
            print(exc.format(), file=sys.stderr)

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rivet",
        description="Rivet v1.0 programming language VM, compiler, and contract checker.",
    )
    parser.add_argument("--version", action="version", version=f"Rivet {__version__}")
    parser.add_argument(
        "--engine",
        choices=("vm", "interp"),
        default="vm",
        help="Execution engine (default: vm)",
    )
    sub = parser.add_subparsers(dest="command")

    p_run = sub.add_parser("run", help="Execute a .rvt file")
    p_run.add_argument("file", help="Path to the .rvt file")
    p_run.add_argument("--engine", choices=("vm", "interp"), default="vm")

    p_check = sub.add_parser("check", help="Run static & dataflow contract checks")
    p_check.add_argument("file", help="Path to the .rvt file")

    p_dis = sub.add_parser("dis", help="Disassemble compiled bytecode for a .rvt file")
    p_dis.add_argument("file", help="Path to the .rvt file")

    p_fmt = sub.add_parser("fmt", help="Format a .rvt file")
    p_fmt.add_argument("file", help="Path to the .rvt file")
    p_fmt.add_argument("-w", "--write", action="store_true", help="Write changes in place")

    p_test = sub.add_parser("test", help="Run test_*.rvt files")
    p_test.add_argument("target", nargs="?", default=".", help="File or directory")
    p_test.add_argument("--engine", choices=("vm", "interp"), default="vm")

    p_ast = sub.add_parser("ast", help="Print the parsed AST of a .rvt file")
    p_ast.add_argument("file", help="Path to the .rvt file")

    p_tok = sub.add_parser("tokens", help="Print the token stream of a .rvt file")
    p_tok.add_argument("file", help="Path to the .rvt file")

    p_repl = sub.add_parser("repl", help="Start the interactive Rivet REPL")
    p_repl.add_argument("--engine", choices=("vm", "interp"), default="vm")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args_list = list(argv if argv is not None else sys.argv[1:])
    if not args_list:
        return cmd_repl()

    known = {
        "run",
        "check",
        "dis",
        "fmt",
        "test",
        "ast",
        "tokens",
        "repl",
        "-h",
        "--help",
        "--version",
        "--engine",
    }
    if args_list[0] not in known and not args_list[0].startswith("-"):
        return cmd_run(args_list[0])

    parser = build_parser()
    args = parser.parse_args(args_list)

    if args.command == "run":
        return cmd_run(args.file, engine=args.engine)
    if args.command == "check":
        return cmd_check(args.file)
    if args.command == "dis":
        return cmd_dis(args.file)
    if args.command == "fmt":
        return cmd_fmt(args.file, write=args.write)
    if args.command == "test":
        return cmd_test(args.target, engine=args.engine)
    if args.command == "ast":
        return cmd_ast(args.file)
    if args.command == "tokens":
        return cmd_tokens(args.file)
    if args.command == "repl":
        return cmd_repl(engine=args.engine)
    return cmd_repl(engine=args.engine)
