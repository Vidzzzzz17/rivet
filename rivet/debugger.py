"""Read-only local debugger for Rivet's managed bytecode virtual machine.

The trace runs before actual VM opcodes, not an interpreter simulation. The
debugger does not execute inspection expressions or call value invariants.
"""
from __future__ import annotations

import argparse
from itertools import islice
import math
from pathlib import Path
import re
import sys
from typing import Optional, TextIO

from . import compile_source
from .bytecode import CodeObject, CompiledStructDef, Instruction, OpCode
from .bytecode_io import load_bytecode
from .errors import RivetError
from .runtime import (
    Environment, RivetBoundMethod, RivetBuiltin, RivetInstance,
    RivetMap, RivetModule, RivetRange, RivetStruct,
)
from .vm import CompiledFunction, VirtualMachine, _CallFrame

MAX_SOURCE = 2 * 1024 * 1024
MAX_COMMAND = 4096
MAX_BREAKPOINTS = 256
MAX_LOCALS = 64
MAX_SCOPES = 32
MAX_DISPLAY = 256
MAX_ITEMS = 8
MAX_DEPTH = 3
MAX_NODES = 40
DEFAULT_BUDGET = 1_000_000
MAX_BUDGET = 10_000_000

# These instructions implement compiler bookkeeping rather than a source
# expression. They remain visible in single-instruction mode.
_BOOKKEEPING = {
    OpCode.NOP, OpCode.PUSH_SCOPE, OpCode.POP_SCOPE, OpCode.POP_TRY,
    OpCode.SETUP_TRY, OpCode.BEGIN_FINALLY, OpCode.END_FINALLY,
}


class DebugAbort(Exception):
    """Stop the debug run without exposing a catchable Rivet exception."""


class DebugLimit(DebugAbort):
    """A bounded debugger resource was exhausted."""


def _safe_text(text: str, limit: int = 120) -> str:
    """One-line, control-character-safe output with bounded input and output."""
    clipped = text[:limit]
    # Escape control/format characters without escaping ordinary Unicode.
    escaped = "".join(c if c.isprintable() else ascii(c)[1:-1] for c in clipped)
    return escaped[:limit] + ("…" if len(text) > limit or len(escaped) > limit else "")


def _integer(value: int) -> str:
    # Huge Python ints are intentionally not decimal-expanded for display.
    bits = value.bit_length()
    return str(value) if bits <= 256 else f"<integer {bits} bits>"


def preview_value(value) -> str:
    """Bounded structural inspection; never invokes user code or host repr."""
    active: set[int] = set()
    remaining = MAX_NODES

    def render(v, depth: int) -> str:
        nonlocal remaining
        if remaining <= 0:
            return "…"
        remaining -= 1
        if v is None:
            return "none"
        if type(v) is bool:
            return "true" if v else "false"
        if type(v) is int:
            return _integer(v)
        if type(v) is float:
            return repr(v) if math.isfinite(v) else ("nan" if math.isnan(v) else "inf" if v > 0 else "-inf")
        if type(v) is str:
            # ascii() escapes newlines, control and invisible Unicode, and
            # only a bounded slice is ever rendered.
            return ascii(v[:80]) + ("…" if len(v) > 80 else "")
        if type(v) is RivetRange:
            return f"range({_integer(v.start)}, {_integer(v.stop)}, {_integer(v.step)})"
        if type(v) is CompiledFunction:
            return f"<fn {_safe_text(v.code.name, 80)}>"
        if type(v) is RivetBuiltin:
            return f"<builtin {_safe_text(v.name, 80)}>"
        if type(v) is RivetStruct:
            return f"<struct {_safe_text(v.name, 80)}>"
        if type(v) is RivetModule:
            return f"<module {_safe_text(v.name, 80)}>"
        if type(v) is RivetBoundMethod:
            return "<bound method>"
        if type(v) not in (list, RivetMap, RivetInstance):
            # Do not use type(v).__name__ / repr(v) on an arbitrary host object.
            return "<opaque value>"
        ident = id(v)
        if ident in active:
            return "<cycle>"
        if depth >= MAX_DEPTH:
            return "…"
        active.add(ident)
        try:
            if type(v) is list:
                parts = [render(item, depth + 1) for item in islice(v, MAX_ITEMS)]
                if len(v) > MAX_ITEMS:
                    parts.append("…")
                return "[" + ", ".join(parts) + "]"
            if type(v) is RivetMap:
                # RivetMap.items() materializes every entry; inspect a bounded
                # prefix of its actual backing values without copying them.
                pairs = islice(v._data.values(), MAX_ITEMS)
                parts = [f"{render(k, depth+1)}: {render(item, depth+1)}" for k, item in pairs]
                if len(v._data) > MAX_ITEMS:
                    parts.append("…")
                return "{" + ", ".join(parts) + "}"
            # Invariant validation can execute Rivet functions; never call it
            # merely to inspect a paused instance, even inside its mutation.
            parts = [f"{_safe_text(k, 48)}: {render(item, depth+1)}"
                     for k, item in islice(v.fields.items(), MAX_ITEMS)]
            if len(v.fields) > MAX_ITEMS:
                parts.append("…")
            return _safe_text(v.struct.name, 80) + "{" + ", ".join(parts) + "}"
        finally:
            active.remove(ident)

    text = render(value, 0)
    return text[:MAX_DISPLAY] + ("…" if len(text) > MAX_DISPLAY else "")


def visible_locals(env: Environment):
    """Return a bounded prefix in nearest-scope-first order, excluding builtins."""
    seen: set[str] = set()
    inspected = 0
    for _ in range(MAX_SCOPES):
        if env is None:
            break
        for name, value in env.values.items():
            inspected += 1
            if inspected > MAX_LOCALS * 4:
                return
            if name in seen:
                continue
            seen.add(name)
            if type(value) is RivetBuiltin:
                continue
            yield name, value
        env = env.parent


def lookup_local(env: Environment, name: str):
    for _ in range(MAX_SCOPES):
        if env is None:
            break
        if name in env.values:
            return True, env.values[name]
        env = env.parent
    return False, None


def _source_lines(code: CodeObject) -> list[str]:
    # Imported or serialized source might be large; never read external files
    # for a source listing or allocate an unbounded source display.
    return code.source[:MAX_SOURCE].splitlines()


def _source_step(code: CodeObject, ip: int, lines: list[str]) -> bool:
    ins = code.instructions[ip]
    line = ins.span.line
    if not 1 <= line <= len(lines) or ins.op in _BOOKKEEPING:
        return False
    text = lines[line - 1].strip()
    if not text or text.startswith("#"):
        return False
    if ins.op == OpCode.JUMP:
        # Compiler branches and loop backedges are not source statements;
        # explicit break/continue are.
        return bool(re.match(r"^(break|continue)\b", text))
    # The compiler emits an implicit final LOAD_CONST none / RETURN on the
    # declaration span (module epilogue has the synthetic 1:1:1 span).
    if ip >= len(code.instructions) - 2 and len(code.instructions) >= 2:
        tail, ret = code.instructions[-2:]
        if (tail.op == OpCode.LOAD_CONST and ret.op == OpCode.RETURN
                and type(tail.arg) is int and 0 <= tail.arg < len(code.constants)
                and code.constants[tail.arg] is None and tail.span == ret.span):
            if (tail.span.line == tail.span.col == tail.span.end_col == 1
                    or bool(re.match(r"^fn\b", text))):
                return False
    return True


def _nested_codes(code: CodeObject):
    """Traverse functions, default expressions, contracts and struct methods."""
    work = [code]
    seen: set[int] = set()
    while work:
        current = work.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        for p in current.params:
            if p.default_code is not None:
                work.append(p.default_code)
        for c in current.contracts:
            work.append(c.cond_code)
            work.extend(old for _, old in c.old_exprs)
        for c in current.constants:
            if isinstance(c, CodeObject):
                work.append(c)
            elif isinstance(c, CompiledStructDef):
                work.extend(method for _, method in c.methods)
                for contract in c.invariants:
                    work.append(contract.cond_code)
                    work.extend(old for _, old in contract.old_exprs)


class Debugger:
    def __init__(
        self, code: CodeObject, *, commands: TextIO, output: TextIO,
        diagnostics: TextIO, budget: int = DEFAULT_BUDGET,
        start_continuing: bool = False,
    ) -> None:
        if type(budget) is not int or not 1 <= budget <= MAX_BUDGET:
            raise ValueError(f"Instruction budget must be 1..{MAX_BUDGET}")
        self.code = code
        self.commands = commands
        self.output = output
        self.diagnostics = diagnostics
        self.budget = budget
        self.executed = 0
        self.mode = "continue" if start_continuing else "step"
        self.breakpoints: set[tuple[str, int]] = set()
        self._previous_frame: Optional[_CallFrame] = None
        self._previous_line = -1
        self._previous_ip = -1
        self._current_code: Optional[CodeObject] = None
        self._lines: list[str] = []
        self._line_cache: dict[str, set[int]] = {}
        self._roots = {code.filename: code}
        self._source_cache: dict[int, tuple[str, list[str]]] = {}

    def _say(self, text=""):
        print(text, file=self.diagnostics, flush=True)

    def executable_lines(self, code: CodeObject) -> set[int]:
        filename = code.filename
        if filename not in self._line_cache:
            lines: set[int] = set()
            # A file's nested code shares its embedded source, so use one
            # source-line split and scan each instruction at most once.
            source_lines = _source_lines(code)
            for nested in _nested_codes(code):
                if nested.filename != filename:
                    continue
                for ip in range(len(nested.instructions)):
                    if _source_step(nested, ip, source_lines):
                        lines.add(nested.instructions[ip].span.line)
            if len(self._line_cache) >= 16:
                self._line_cache.clear()
            self._line_cache[filename] = lines
        return self._line_cache[filename]

    def add_breakpoint(self, code: CodeObject, line: int) -> bool:
        # For a function pause, consider its current source plus the original
        # top-level code where available (breakpoints may target sibling functions).
        code = self._roots.get(code.filename, code)
        if line not in self.executable_lines(code):
            return False
        pair = (code.filename, line)
        if pair not in self.breakpoints and len(self.breakpoints) >= MAX_BREAKPOINTS:
            raise DebugLimit("Too many breakpoints (limit 256).")
        self.breakpoints.add(pair)
        return True

    def _location(self, frame: _CallFrame, instruction: Instruction, reason: str) -> None:
        line = instruction.span.line
        self._say(f"{reason}: {_safe_text(frame.code.filename, 180)}:{line} "
                  f"in {_safe_text(frame.code.name, 80)} [ip={frame.ip} {instruction.op.name}]")
        if 1 <= line <= len(self._lines):
            self._say(f"  {line} | {_safe_text(self._lines[line-1], 180)}")

    def _locals(self, frame: _CallFrame) -> None:
        items = list(islice(visible_locals(frame.env), MAX_LOCALS + 1))
        if not items:
            self._say("(no visible user variables)")
            return
        for name, value in items[:MAX_LOCALS]:
            self._say(f"{_safe_text(name, 80)} = {preview_value(value)}")
        if len(items) > MAX_LOCALS:
            self._say("… (additional variables omitted)")

    def _prompt(self, frame: _CallFrame, instruction: Instruction):
        while True:
            self.diagnostics.write("(rivet-debug) ")
            self.diagnostics.flush()
            raw = self.commands.readline(MAX_COMMAND + 2)
            if not raw:
                raise DebugAbort("End of debugger input; stopped before pending instruction.")
            if len(raw) > MAX_COMMAND:
                raise DebugLimit("Debugger command exceeds 4096 characters.")
            pieces = raw.strip().split()
            if not pieces:
                continue
            name, *args = pieces
            name = {"s":"step", "si":"stepi", "c":"continue", "b":"break",
                    "p":"print", "q":"quit", "h":"help", "?":"help"}.get(name, name)
            if name in ("step", "stepi", "continue") and not args:
                self.mode = name
                return
            if name == "quit" and not args:
                raise DebugAbort("Debugger exited at user request.")
            if name == "help" and not args:
                self._say("step (s): next source line; stepi (si): next opcode; continue (c): run to breakpoint")
                self._say("break LINE (b): set in paused source; clear LINE: remove; breakpoints: list")
                self._say("locals: visible values; print NAME (p): inspect a binding; where: current source/opcode")
                self._say("quit (q): stop without running the pending opcode; help (h)")
                continue
            if name == "where" and not args:
                self._location(frame, instruction, "Paused")
                continue
            if name == "locals" and not args:
                self._locals(frame)
                continue
            if name == "print" and len(args) == 1 and args[0].isidentifier():
                found, value = lookup_local(frame.env, args[0])
                if found:
                    self._say(f"{_safe_text(args[0],80)} = {preview_value(value)}")
                else:
                    self._say(f"Unknown visible binding: {_safe_text(args[0],80)}")
                continue
            if name in ("break", "clear") and len(args) == 1 and re.fullmatch(r"[0-9]{1,9}", args[0]):
                line = int(args[0])
                if name == "break":
                    if self.add_breakpoint(frame.code, line):
                        self._say(f"Breakpoint set: {_safe_text(frame.code.filename,180)}:{line}")
                    else:
                        self._say(f"No executable source instruction at line {line}.")
                elif (frame.code.filename,line) in self.breakpoints:
                    self.breakpoints.remove((frame.code.filename,line))
                    self._say(f"Breakpoint cleared: {_safe_text(frame.code.filename,180)}:{line}")
                else:
                    self._say(f"No breakpoint at line {line}.")
                continue
            if name == "breakpoints" and not args:
                if not self.breakpoints:
                    self._say("(no breakpoints)")
                for filename,line in sorted(self.breakpoints):
                    self._say(f"{_safe_text(filename,180)}:{line}")
                continue
            self._say("Invalid debugger command or arguments. Use help; print accepts a single name, not expressions.")

    def trace(self, frame: _CallFrame, instruction: Instruction) -> None:
        if self.executed >= self.budget:
            raise DebugLimit(f"Instruction budget {self.budget} exhausted.")
        if frame.code is not self._current_code:
            self._current_code = frame.code
            source = frame.code.source
            key = id(source)
            cached = self._source_cache.get(key)
            if cached is None:
                if len(self._source_cache) >= 8:
                    self._source_cache.clear()
                cached = (source, _source_lines(frame.code))
                self._source_cache[key] = cached
            self._lines = cached[1]
            if frame.code.name == "<module>" and frame.code.filename not in self._roots:
                if len(self._roots) >= 16:
                    self._roots = {self.code.filename: self.code}
                    self._line_cache.clear()
                self._roots[frame.code.filename] = frame.code
        line = instruction.span.line
        source_event = _source_step(frame.code, frame.ip, self._lines)
        new_line = (frame is not self._previous_frame or line != self._previous_line
                    or frame.ip <= self._previous_ip)
        if source_event:
            self._previous_frame = frame
            self._previous_line = line
            self._previous_ip = frame.ip
        breakpoint = source_event and new_line and (frame.code.filename,line) in self.breakpoints
        if breakpoint or self.mode == "stepi" or (self.mode == "step" and source_event and new_line):
            self._location(frame,instruction,"Breakpoint" if breakpoint else "Paused")
            self._prompt(frame,instruction)
        self.executed += 1

    def run(self):
        vm = VirtualMachine(output=lambda value: print(value, file=self.output, flush=True),
                            trace_hook=self.trace)
        return vm.execute_code(self.code)


def _load_program(filename: str) -> CodeObject:
    path = Path(filename)
    if path.suffix.lower() == ".rvtc":
        return load_bytecode(str(path))
    if path.suffix.lower() != ".rvt":
        raise ValueError("Debugger accepts .rvt source or .rvtc managed bytecode, not native binaries.")
    with path.open("rb") as handle:
        raw = handle.read(MAX_SOURCE + 1)
    if len(raw) > MAX_SOURCE:
        raise ValueError("Debugger source file exceeds 2 MiB.")
    # Source debugging uses unoptimized code so constant folding doesn't
    # obscure instruction spans. Serialized bytecode is used as provided.
    return compile_source(raw.decode("utf-8"), filename=str(path), optimize=False)


def debug_file(
    filename: str, *, breakpoints=(), start_continuing: bool = False,
    budget: int = DEFAULT_BUDGET, commands: Optional[TextIO] = None,
    output: Optional[TextIO] = None, diagnostics: Optional[TextIO] = None,
) -> int:
    commands = commands if commands is not None else sys.stdin
    output = output if output is not None else sys.stdout
    diagnostics = diagnostics if diagnostics is not None else sys.stderr
    debugger: Optional[Debugger] = None
    try:
        code = _load_program(filename)
        debugger = Debugger(code,commands=commands,output=output,diagnostics=diagnostics,
                            budget=budget,start_continuing=start_continuing)
        for line in breakpoints:
            if not debugger.add_breakpoint(code,line):
                raise ValueError(f"No executable source instruction at line {line}.")
        debugger.run()
        print(f"Program completed ({debugger.executed} VM instructions).",file=diagnostics,flush=True)
        return 0
    except DebugLimit as exc:
        print(f"Debugger stopped: {_safe_text(str(exc),180)}",file=diagnostics)
        return 2
    except DebugAbort as exc:
        print(_safe_text(str(exc),180),file=diagnostics)
        return 0
    except KeyboardInterrupt:
        print("Debugger interrupted.",file=diagnostics)
        return 130
    except RivetError as exc:
        # Use bounded fields, not exc.format(): serialized source/span or a
        # user exception could otherwise expand an oversized source caret.
        location = "" if exc.span is None else f" at {_safe_text(exc.span.filename,180)}:{exc.span.line}:{exc.span.col}"
        print(f"{exc.kind}: {_safe_text(exc.message,512)}{location}",file=diagnostics)
        if exc.call_stack:
            for name,span in exc.call_stack[-12:]:
                print(f"  at {_safe_text(name,80)} ({_safe_text(span.filename,180)}:{span.line}:{span.col})",file=diagnostics)
        return 1
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"Debugger error: {_safe_text(str(exc),512)}",file=diagnostics)
        return 2
    except (IndexError, KeyError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
        print(f"Debugger error: invalid or failed managed bytecode ({type(exc).__name__}).",file=diagnostics)
        return 1


def add_debug_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("file",help="Path to a .rvt source or .rvtc managed bytecode file")
    parser.add_argument("-b","--break",dest="breakpoints",action="append",type=int,default=[],
                        metavar="LINE",help="Set a breakpoint in the entry source (repeatable)")
    parser.add_argument("--continue",dest="start_continuing",action="store_true",
                        help="Start running until a breakpoint instead of pausing initially")
    parser.add_argument("--max-instructions",type=int,default=DEFAULT_BUDGET,
                        help=f"Debug-run opcode budget, 1..{MAX_BUDGET}")


def main(argv=None) -> int:
    parser=argparse.ArgumentParser(description="Debug Rivet's local managed VM (not native executables).")
    add_debug_arguments(parser)
    ns=parser.parse_args(argv)
    return debug_file(ns.file,breakpoints=ns.breakpoints,start_continuing=ns.start_continuing,
                      budget=ns.max_instructions)


if __name__=="__main__":
    raise SystemExit(main())
