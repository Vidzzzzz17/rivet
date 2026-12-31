"""Bytecode definitions and disassembler for the Rivet Virtual Machine."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, List, Optional, Tuple

from .errors import SourceSpan


class OpCode(Enum):
    NOP = auto()
    LOAD_CONST = auto()
    LOAD_VAR = auto()
    DEFINE_VAR = auto()
    STORE_VAR = auto()
    LOAD_OLD = auto()
    POP = auto()
    DUP = auto()
    DUP_TWO = auto()
    SWAP = auto()

    BUILD_LIST = auto()
    BUILD_MAP = auto()
    BUILD_INTERP = auto()

    BINARY_OP = auto()
    UNARY_OP = auto()

    GET_INDEX = auto()
    SET_INDEX = auto()
    GET_ATTR = auto()
    SET_ATTR = auto()

    SAY = auto()

    JUMP = auto()
    JUMP_IF_FALSE = auto()
    JUMP_IF_FALSE_OR_POP = auto()
    JUMP_IF_TRUE_OR_POP = auto()

    PUSH_SCOPE = auto()
    POP_SCOPE = auto()

    MAKE_ITER = auto()
    FOR_ITER = auto()

    MAKE_FUNCTION = auto()
    MAKE_STRUCT = auto()
    CALL = auto()
    RETURN = auto()

    THROW = auto()
    SETUP_TRY = auto()
    POP_TRY = auto()
    BEGIN_FINALLY = auto()
    END_FINALLY = auto()
    UNWIND_JUMP = auto()  # (target_ip, scope_depth, try_depth, finally_depth)

    IMPORT = auto()
    FROM_IMPORT = auto()


@dataclass(frozen=True)
class Instruction:
    op: OpCode
    arg: Any = None
    span: SourceSpan = field(default_factory=SourceSpan)


@dataclass
class CompiledParam:
    name: str
    default_code: Optional["CodeObject"] = None
    is_rest: bool = False


@dataclass
class CompiledContract:
    kind: str  # "requires", "ensures", "invariant"
    expr_text: str
    message: Optional[str]
    cond_code: "CodeObject"
    old_exprs: List[Tuple[str, "CodeObject"]]  # (label, code)
    ident_names: List[str]
    span: SourceSpan


@dataclass
class CodeObject:
    name: str
    instructions: List[Instruction] = field(default_factory=list)
    constants: List[Any] = field(default_factory=list)
    params: List[CompiledParam] = field(default_factory=list)
    contracts: List[CompiledContract] = field(default_factory=list)
    source: str = ""
    filename: str = "<stdin>"


@dataclass
class CompiledStructDef:
    name: str
    invariants: List[CompiledContract]
    methods: List[Tuple[str, CodeObject]]
    span: SourceSpan
    source: str


def disassemble(code: CodeObject, *, indent: int = 0) -> str:
    """Format a :class:`CodeObject` into human-readable bytecode disassembly."""
    pad = "  " * indent
    lines: List[str] = [f"{pad}=== {code.name} ({code.filename}) ==="]
    for ip, ins in enumerate(code.instructions):
        arg_str = ""
        if ins.op == OpCode.LOAD_CONST and isinstance(ins.arg, int) and 0 <= ins.arg < len(code.constants):
            val = code.constants[ins.arg]
            if isinstance(val, CodeObject):
                arg_str = f"{ins.arg} (<code {val.name}>)"
            elif isinstance(val, CompiledStructDef):
                arg_str = f"{ins.arg} (<struct {val.name}>)"
            else:
                arg_str = f"{ins.arg} ({val!r})"
        elif ins.arg is not None:
            arg_str = repr(ins.arg)
        lines.append(f"{pad}  {ip:04d}  {ins.op.name:<22} {arg_str}  [line {ins.span.line}]")

    for c in code.contracts:
        lines.append(f"{pad}  -- {c.kind}: {c.expr_text} --")
        lines.append(disassemble(c.cond_code, indent=indent + 2))
        for label, ocode in c.old_exprs:
            lines.append(f"{pad}    -- snapshot {label} --")
            lines.append(disassemble(ocode, indent=indent + 3))

    for const in code.constants:
        if isinstance(const, CodeObject):
            lines.append("")
            lines.append(disassemble(const, indent=indent + 1))
        elif isinstance(const, CompiledStructDef):
            for _, mcode in const.methods:
                lines.append("")
                lines.append(disassemble(mcode, indent=indent + 1))
    return "\n".join(lines)
