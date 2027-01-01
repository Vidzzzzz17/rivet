"""Command-line interface for Rivet."""

from __future__ import annotations

import argparse
from dataclasses import fields, is_dataclass
import os
import sys
import time
from typing import Any, List, Optional, Sequence

from . import __version__, check_source, compile_source, run_source
from .bytecode import disassemble
from .bytecode_io import load_bytecode, save_bytecode
from .errors import RivetError
from .formatter import format_source
from .interpreter import Interpreter
from .lexer import Lexer
from .native import emit_c, build_native, emit_library, build_library, library_suffix
from pathlib import Path
from .parser import Parser
from .runtime import RivetBuiltin, RivetFunction, format_value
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


def cmd_run(
    path: str,
    *,
    engine: str = "vm",
    optimize: bool = True,
    show_time: bool = False,
) -> int:
    if path.endswith(".rvtc"):
        try:
            t0 = time.perf_counter()
            code = load_bytecode(path)
            t1 = time.perf_counter()
            VirtualMachine().execute_code(code)
            t2 = time.perf_counter()
            if show_time:
                print(
                    f"[load: {(t1 - t0) * 1000:.2f}ms | exec: {(t2 - t1) * 1000:.2f}ms]",
                    file=sys.stderr,
                )
        except RivetError as exc:
            print(exc.format(), file=sys.stderr)
            return 1
        except (IndexError, KeyError, TypeError, AttributeError, ValueError, OverflowError) as exc:
            print(f"Error: Invalid or failed compiled bytecode ({type(exc).__name__})", file=sys.stderr)
            return 1
        return 0

    source = _read_file(path)
    if source is None:
        return 1
    try:
        t0 = time.perf_counter()
        if engine == "vm":
            code = compile_source(source, filename=path, optimize=optimize)
            t1 = time.perf_counter()
            VirtualMachine().execute_code(code)
            t2 = time.perf_counter()
            if show_time:
                opt_lbl = "opt" if optimize else "no-opt"
                print(
                    f"[compile ({opt_lbl}): {(t1 - t0) * 1000:.2f}ms | exec: {(t2 - t1) * 1000:.2f}ms]",
                    file=sys.stderr,
                )
        else:
            run_source(source, filename=path, engine=engine, optimize=optimize)
            t2 = time.perf_counter()
            if show_time:
                print(f"[interp total: {(t2 - t0) * 1000:.2f}ms]", file=sys.stderr)
    except RivetError as exc:
        print(exc.format(), file=sys.stderr)
        return 1
    return 0


def cmd_compile(path: str, *, out_path: Optional[str] = None, optimize: bool = True) -> int:
    source = _read_file(path)
    if source is None:
        return 1
    dest = out_path or (os.path.splitext(path)[0] + ".rvtc")
    try:
        code = compile_source(source, filename=path, optimize=optimize)
        save_bytecode(code, dest)
    except (RivetError, OSError, ValueError) as exc:
        msg = exc.format() if isinstance(exc, RivetError) else str(exc)
        print(msg, file=sys.stderr)
        return 1
    print(f"Compiled {path} -> {dest}")
    return 0


def cmd_check(path: str, *, show_proofs: bool = False) -> int:
    source = _read_file(path)
    if source is None:
        return 1
    issues, proofs = check_source(source, filename=path, return_proofs=True)

    if show_proofs and proofs:
        print(f"Contract proofs for {path}:")
        proven = sum(1 for p in proofs if p.status == "PROVEN")
        runtime = sum(1 for p in proofs if p.status == "RUNTIME")
        violated = sum(1 for p in proofs if p.status == "VIOLATED")
        for p in proofs:
            print(f"  [{p.status:<8}] {p.fn_name} requires `{p.contract}` ({p.span.line}:{p.span.col})")
        print(f"Summary: {proven} proven, {runtime} runtime, {violated} violated\n")

    if not issues:
        print(f"OK: {path} (0 issues)")
        return 0
    for issue in issues:
        print(issue.format(), file=sys.stderr)
        print(file=sys.stderr)
    print(f"Found {len(issues)} issue(s) in {path}.", file=sys.stderr)
    return 1


def cmd_dis(path: str, *, optimize: bool = True) -> int:
    if path.endswith(".rvtc"):
        try:
            print(disassemble(load_bytecode(path)))
            return 0
        except RivetError as exc:
            print(exc.format(), file=sys.stderr)
            return 1
    source = _read_file(path)
    if source is None:
        return 1
    try:
        code = compile_source(source, filename=path, optimize=optimize)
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
    suite_start = time.perf_counter()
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
                if k.startswith("test_") and isinstance(v, (CompiledFunction, RivetFunction))
            ]
            if not test_fns:
                print(f"PASS {path}")
                passed += 1
                continue
            for name, fn in test_fns:
                t0 = time.perf_counter()
                try:
                    if isinstance(fn, CompiledFunction):
                        span = fn.code.instructions[0].span if fn.code.instructions else None
                    else:
                        span = fn.span
                    rt._call(fn, [], span)
                    ms = (time.perf_counter() - t0) * 1000
                    print(f"PASS {path}::{name} ({ms:.2f}ms)")
                    passed += 1
                except RivetError as exc:
                    print(f"FAIL {path}::{name}", file=sys.stderr)
                    print(exc.format(), file=sys.stderr)
                    failed += 1
        except RivetError as exc:
            print(f"FAIL {path}", file=sys.stderr)
            print(exc.format(), file=sys.stderr)
            failed += 1

    total_ms = (time.perf_counter() - suite_start) * 1000
    print(f"\nRivet tests ({engine}): {passed} passed, {failed} failed ({total_ms:.2f}ms)")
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
                print("  :dis <expr>     Disassemble optimized bytecode")
                print("  :check <expr>   Statically check & show proofs")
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
                issues, proofs = check_source(snippet, filename="<repl>", return_proofs=True)
                for p in proofs:
                    print(f"  [{p.status:<8}] {p.fn_name} requires `{p.contract}`")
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
        description=f"Rivet {__version__}: VM, optimizer, native compiler and advisory contract checker.",
    )
    parser.add_argument("--version", action="version", version=f"Rivet {__version__}")
    parser.add_argument("--engine", choices=("vm", "interp"), default="vm")
    sub = parser.add_subparsers(dest="command")

    p_run = sub.add_parser("run", help="Execute a .rvt or .rvtc file")
    p_run.add_argument("file", help="Path to the .rvt or .rvtc file")
    p_run.add_argument("--engine", choices=("vm", "interp"), default="vm")
    p_run.add_argument("--no-opt", action="store_true", help="Disable peephole optimizer")
    p_run.add_argument("--time", action="store_true", help="Print compile and execution timings")

    p_debug = sub.add_parser("debug", help="Debug local managed VM bytecode (not native executables)")
    p_debug.add_argument("file", help="Path to the .rvt source or .rvtc managed bytecode")
    p_debug.add_argument("-b", "--break", dest="breakpoints", type=int, action="append", default=[], metavar="LINE",
                         help="Set an entry-source breakpoint (repeatable)")
    p_debug.add_argument("--continue", dest="start_continuing", action="store_true",
                         help="Run until a breakpoint instead of pausing initially")
    p_debug.add_argument("--max-instructions", type=int, default=1_000_000,
                         help="Debug-run opcode budget, 1..10000000")

    p_compile = sub.add_parser("compile", help="Compile a .rvt file to .rvtc bytecode")
    p_compile.add_argument("file", help="Path to the .rvt file")
    p_compile.add_argument("-o", "--out", default=None, help="Output .rvtc path")
    p_compile.add_argument("--no-opt", action="store_true", help="Disable peephole optimizer")

    p_native = sub.add_parser("build", help="Build a checked native executable (experimental)")
    p_native.add_argument("file", help="Path to the .rvt source file")
    p_native.add_argument("-o", "--out", help="New executable path")
    p_native.add_argument("--cc", help="Installed GCC-compatible compiler executable")
    p_native.add_argument("--opt-level",choices=("0","1","2","3","s"),default="2",help="C optimizer level; checked semantics retained")
    p_native.add_argument("--intrinsic-checks",action="store_true",help="Experimental compiler overflow intrinsics, benchmark on your workload")
    p_native.add_argument("--project-root", help="Explicit root allowed for native imports")
    p_native.add_argument("--link-c", action="append", default=[], metavar="FILE", help="Explicit trusted C adapter .c/.o/.obj (repeatable; foreign imports only)")

    p_library = sub.add_parser("build-lib", help="Build a checked native scalar/numeric-slice C ABI library")
    p_library.add_argument("file", help="Path to declarations-only .rvt source")
    p_library.add_argument("--export", action="append", required=True, help="Explicit concrete function name (repeatable)")
    p_library.add_argument("-o", "--out", help="New .dll, .so or .dylib path")
    p_library.add_argument("--cc", help="Installed GCC-compatible compiler")
    p_library.add_argument("--opt-level",choices=("0","1","2","3","s"),default="2")
    p_library.add_argument("--intrinsic-checks",action="store_true")
    p_library.add_argument("--project-root", help="Explicit root allowed for native imports")
    p_header = sub.add_parser("abi-header", help="Print the matching C ABI header; does not compile or run")
    p_header.add_argument("file", help="Path to declarations-only .rvt source")
    p_header.add_argument("--export", action="append", required=True, help="Explicit concrete function name (repeatable)")
    p_header.add_argument("--project-root", help="Explicit root allowed for native imports")

    p_emit = sub.add_parser("emit-c", help="Print experimental checked C11 output")
    p_emit.add_argument("file", help="Path to the .rvt source file")
    p_emit.add_argument("--project-root", help="Explicit root allowed for native imports")

    p_native_check = sub.add_parser("native-check", help="Type-check native source without building or running it")
    p_native_check.add_argument("file", help="Path to the native .rvt source file")
    p_native_check.add_argument("--project-root", help="Explicit root allowed for native imports")

    p_check = sub.add_parser("check", help="Run static & branch-sensitive contract proofs")
    p_check.add_argument("file", help="Path to the .rvt file")
    p_check.add_argument("--proofs", action="store_true", help="Print proof status for every call site")

    p_dis = sub.add_parser("dis", help="Disassemble compiled bytecode (.rvt or .rvtc)")
    p_dis.add_argument("file", help="Path to the .rvt or .rvtc file")
    p_dis.add_argument("--no-opt", action="store_true", help="Disable peephole optimizer")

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
        "compile",
        "debug",
        "build",
        "build-lib",
        "abi-header",
        "emit-c",
        "native-check",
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
        return cmd_run(args.file, engine=args.engine, optimize=not args.no_opt, show_time=args.time)
    if args.command == "debug":
        from .debugger import debug_file
        return debug_file(args.file, breakpoints=args.breakpoints, start_continuing=args.start_continuing,
                          budget=args.max_instructions)
    if args.command == "compile":
        return cmd_compile(args.file, out_path=args.out, optimize=not args.no_opt)
    if args.command in ("build-lib", "abi-header"):
        source = _read_file(args.file)
        if source is None:
            return 1
        try:
            root = Path(args.project_root).resolve() if args.project_root else Path(args.file).resolve().parent
            if args.command == "abi-header":
                _, header = emit_library(source, args.export, filename=args.file, module_root=root)
                print(header, end="")
            else:
                out = Path(args.out or str(Path(args.file).with_suffix(library_suffix())))
                built = build_library(source, out, args.export, filename=args.file, compiler=args.cc, module_root=root,opt_level=args.opt_level,intrinsic_checks=args.intrinsic_checks)
                print(f"Built native library: {built}")
        except RivetError as exc:
            print(exc.format(), file=sys.stderr)
            return 1
        return 0
    if args.command in ("build", "emit-c", "native-check"):
        source = _read_file(args.file)
        if source is None:
            return 1
        try:
            root = Path(args.project_root).resolve() if args.project_root else Path(args.file).resolve().parent
            if args.command == "emit-c":
                print(emit_c(source, filename=args.file, module_root=root), end="")
            elif args.command == "native-check":
                emit_c(source, filename=args.file, module_root=root)
                print(f"OK: {args.file} (native type and subset checks passed)")
            else:
                suffix = ".exe" if os.name == "nt" else ".native"
                out = Path(args.out or str(Path(args.file).with_suffix(suffix)))
                built = build_native(source, out, filename=args.file, compiler=args.cc, module_root=root,opt_level=args.opt_level,intrinsic_checks=args.intrinsic_checks,link_c=args.link_c)
                print(f"Built native executable: {built}")
        except RivetError as exc:
            print(exc.format(), file=sys.stderr)
            return 1
        return 0
    if args.command == "check":
        return cmd_check(args.file, show_proofs=args.proofs)
    if args.command == "dis":
        return cmd_dis(args.file, optimize=not args.no_opt)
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
