"""Safe JSON-based bytecode serializer for ``.rvtc`` compiled Rivet files."""

from __future__ import annotations

import json
from typing import Any, Dict, List

from .bytecode import (
    CodeObject,
    CompiledContract,
    CompiledParam,
    CompiledStructDef,
    Instruction,
    OpCode,
)
from .errors import RivetError, SourceSpan


RVTC_MAGIC = "RVTC"
RVTC_FORMAT_VERSION = 2
MAX_RVTC_BYTES = 16 * 1024 * 1024
MAX_CODE_DEPTH = 64


def _encode_span(span: SourceSpan) -> List[Any]:
    return [span.filename, span.line, span.col, span.end_col]


def _decode_span(data: List[Any]) -> SourceSpan:
    return SourceSpan(filename=str(data[0]), line=int(data[1]), col=int(data[2]), end_col=int(data[3]))


def _encode_const(val: Any) -> Dict[str, Any]:
    if val is None:
        return {"t": "none"}
    if isinstance(val, bool):
        return {"t": "bool", "v": val}
    if isinstance(val, int):
        return {"t": "int", "v": val}
    if isinstance(val, float):
        return {"t": "float", "v": val}
    if isinstance(val, str):
        return {"t": "str", "v": val}
    if isinstance(val, CodeObject):
        return {"t": "code", "v": encode_code(val)}
    if isinstance(val, CompiledStructDef):
        return {
            "t": "struct",
            "v": {
                "name": val.name,
                "invariants": [_encode_contract(c) for c in val.invariants],
                "methods": [[m, encode_code(mc)] for m, mc in val.methods],
                "span": _encode_span(val.span),
                "source": val.source,
            },
        }
    raise ValueError(f"Unsupported constant type for .rvtc: {type(val).__name__}")


def _decode_const(data: Dict[str, Any]) -> Any:
    tag = data["t"]
    if tag == "none":
        return None
    if tag == "bool":
        return bool(data["v"])
    if tag == "int":
        return int(data["v"])
    if tag == "float":
        return float(data["v"])
    if tag == "str":
        return str(data["v"])
    if tag == "code":
        return decode_code(data["v"])
    if tag == "struct":
        sv = data["v"]
        return CompiledStructDef(
            name=sv["name"],
            invariants=[_decode_contract(c) for c in sv["invariants"]],
            methods=[(m, decode_code(mc)) for m, mc in sv["methods"]],
            span=_decode_span(sv["span"]),
            source=sv["source"],
        )
    raise RivetError(f"Corrupt .rvtc constant tag: {tag!r}")


def _encode_arg(arg: Any) -> Any:
    if arg is None or isinstance(arg, (bool, int, float, str)):
        return arg
    if isinstance(arg, tuple):
        return {"__tuple__": [_encode_arg(x) for x in arg]}
    if isinstance(arg, list):
        return [_encode_arg(x) for x in arg]
    raise ValueError(f"Unsupported instruction arg type: {type(arg).__name__}")


def _decode_arg(arg: Any) -> Any:
    if isinstance(arg, dict) and "__tuple__" in arg:
        return tuple(_decode_arg(x) for x in arg["__tuple__"])
    if isinstance(arg, list):
        return [_decode_arg(x) for x in arg]
    return arg


def _encode_contract(c: CompiledContract) -> Dict[str, Any]:
    return {
        "kind": c.kind,
        "expr_text": c.expr_text,
        "message": c.message,
        "cond_code": encode_code(c.cond_code),
        "old_exprs": [[lbl, encode_code(oc)] for lbl, oc in c.old_exprs],
        "ident_names": list(c.ident_names),
        "span": _encode_span(c.span),
    }


def _decode_contract(d: Dict[str, Any]) -> CompiledContract:
    return CompiledContract(
        kind=d["kind"],
        expr_text=d["expr_text"],
        message=d["message"],
        cond_code=decode_code(d["cond_code"]),
        old_exprs=[(lbl, decode_code(oc)) for lbl, oc in d["old_exprs"]],
        ident_names=list(d["ident_names"]),
        span=_decode_span(d["span"]),
    )


def encode_code(code: CodeObject) -> Dict[str, Any]:
    return {
        "name": code.name,
        "instructions": [
            [ins.op.name, _encode_arg(ins.arg), _encode_span(ins.span)]
            for ins in code.instructions
        ],
        "constants": [_encode_const(c) for c in code.constants],
        "params": [
            {
                "name": p.name,
                "default_code": encode_code(p.default_code) if p.default_code is not None else None,
                "is_rest": p.is_rest,
            }
            for p in code.params
        ],
        "contracts": [_encode_contract(c) for c in code.contracts],
        "source": code.source,
        "filename": code.filename,
    }


def decode_code(data: Dict[str, Any]) -> CodeObject:
    return CodeObject(
        name=data["name"],
        instructions=[
            Instruction(op=OpCode[op_name], arg=_decode_arg(arg), span=_decode_span(sp))
            for op_name, arg, sp in data["instructions"]
        ],
        constants=[_decode_const(c) for c in data["constants"]],
        params=[
            CompiledParam(
                name=p["name"],
                default_code=decode_code(p["default_code"]) if p["default_code"] is not None else None,
                is_rest=bool(p["is_rest"]),
            )
            for p in data["params"]
        ],
        contracts=[_decode_contract(c) for c in data["contracts"]],
        source=data["source"],
        filename=data["filename"],
    )


def save_bytecode(code: CodeObject, path: str) -> None:
    payload = {
        "magic": RVTC_MAGIC,
        "version": RVTC_FORMAT_VERSION,
        "code": encode_code(code),
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_RVTC_BYTES:
        raise RivetError("Compiled bytecode exceeds 16 MiB limit")
    with open(path, "wb") as fh:
        fh.write(raw)


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise RivetError(f"Corrupt .rvtc: {message}")


def _validate_span(data: Any) -> None:
    _require(isinstance(data, list) and len(data) == 4 and isinstance(data[0], str)
             and all(type(x) is int and 1 <= x <= MAX_RVTC_BYTES for x in data[1:]),
             "invalid source span")


def _validate_contract(data: Any, depth: int) -> None:
    _require(isinstance(data, dict) and data["kind"] in ("requires", "ensures", "invariant")
             and isinstance(data["expr_text"], str)
             and (data["message"] is None or isinstance(data["message"], str))
             and isinstance(data["ident_names"], list)
             and all(isinstance(n, str) for n in data["ident_names"])
             and isinstance(data["old_exprs"], list), "invalid contract")
    _validate_span(data["span"])
    old = data["old_exprs"]
    _require(not old or data["kind"] == "ensures", "old() outside ensures")
    for label, inner in old:
        _require(isinstance(label, str), "invalid old() label")
        _validate_code(inner, depth + 1)
    _validate_code(data["cond_code"], depth + 1, len(old))


def _validate_code(data: Any, depth: int = 0, old_count: int = 0) -> None:
    _require(depth <= MAX_CODE_DEPTH, "code nesting exceeds limit")
    _require(isinstance(data, dict) and all(isinstance(data[k], str) for k in ("name", "source", "filename"))
             and all(isinstance(data[k], list) for k in ("instructions", "constants", "params", "contracts")),
             "invalid code object")
    ins = data["instructions"]
    consts = data["constants"]
    _require(bool(ins), "empty instruction stream")
    for c in consts:
        _require(isinstance(c, dict), "invalid constant")
        tag = c["t"]
        if tag == "none":
            continue
        val = c["v"]
        if tag in ("bool", "int", "float", "str"):
            expected = {"bool": bool, "int": int, "float": float, "str": str}[tag]
            _require(type(val) is expected, "wrong constant value type")
        elif tag == "code":
            _validate_code(val, depth + 1)
        elif tag == "struct":
            _require(isinstance(val, dict) and isinstance(val["name"], str) and isinstance(val["source"], str)
                     and isinstance(val["methods"], list) and isinstance(val["invariants"], list), "invalid struct")
            _validate_span(val["span"])
            for contract in val["invariants"]:
                _validate_contract(contract, depth + 1)
            for method_name, inner in val["methods"]:
                _require(isinstance(method_name, str), "invalid method name")
                _validate_code(inner, depth + 1)
        else:
            raise RivetError("Corrupt .rvtc: unknown constant tag")
    for p in data["params"]:
        _require(isinstance(p, dict) and isinstance(p["name"], str) and type(p["is_rest"]) is bool, "invalid parameter")
        if p["default_code"] is not None:
            _validate_code(p["default_code"], depth + 1)
    for contract in data["contracts"]:
        _validate_contract(contract, depth + 1)
    def integer(x: Any, maximum: int) -> bool:
        return type(x) is int and 0 <= x < maximum

    def tuple_arg(arg: Any, length: int) -> bool:
        return isinstance(arg, dict) and set(arg) == {"__tuple__"} and isinstance(arg["__tuple__"], list) and len(arg["__tuple__"]) == length

    for i, item in enumerate(ins):
        _require(isinstance(item, list) and len(item) == 3, f"invalid instruction {i}")
        op, arg, span = item
        _require(isinstance(op, str) and op in OpCode.__members__, f"unknown opcode at instruction {i}")
        _validate_span(span)
        ok = False
        if op in ("LOAD_CONST", "MAKE_FUNCTION", "MAKE_STRUCT"):
            ok = integer(arg, len(consts))
            if ok:
                tag = consts[arg]["t"]
                ok = tag == "code" if op == "MAKE_FUNCTION" else tag == "struct" if op == "MAKE_STRUCT" else tag not in ("code", "struct")
        elif op == "LOAD_OLD":
            ok = integer(arg, old_count)
        elif op in ("LOAD_VAR", "DEFINE_VAR", "STORE_VAR", "GET_ATTR", "SET_ATTR"):
            ok = isinstance(arg, str)
        elif op in ("BUILD_LIST", "BUILD_MAP", "BUILD_INTERP", "CALL"):
            ok = integer(arg, len(ins) + 1)
        elif op in ("JUMP", "JUMP_IF_FALSE", "JUMP_IF_FALSE_OR_POP", "JUMP_IF_TRUE_OR_POP", "FOR_ITER"):
            ok = integer(arg, len(ins))
        elif op == "BINARY_OP":
            ok = arg in ("+", "-", "*", "/", "%", "==", "!=", "<", "<=", ">", ">=", "..")
        elif op == "UNARY_OP":
            ok = arg in ("+", "-", "not")
        elif op == "UNWIND_JUMP" and tuple_arg(arg, 4):
            target, *depths = arg["__tuple__"]
            ok = integer(target, len(ins)) and all(integer(d, len(ins) + 1) for d in depths)
        elif op == "SETUP_TRY" and tuple_arg(arg, 3):
            catch, final, name = arg["__tuple__"]
            ok = (type(catch) is int and type(final) is int
                  and -1 <= catch < len(ins) and -1 <= final < len(ins)
                  and (catch >= 0 or final >= 0)
                  and (name is None or isinstance(name, str))
                  and (final < 0 or ins[final][0] == "BEGIN_FINALLY"))
        elif op == "IMPORT":
            ok = arg is None or isinstance(arg, str)
        elif op == "FROM_IMPORT":
            ok = isinstance(arg, dict) and isinstance(arg.get("__tuple__"), list)
            if ok:
                for pair in arg["__tuple__"]:
                    if not tuple_arg(pair, 2):
                        ok = False
                        break
                    name, alias = pair["__tuple__"]
                    if not isinstance(name, str) or (alias is not None and not isinstance(alias, str)):
                        ok = False
                        break
        elif op in ("NOP", "POP", "DUP", "DUP_TWO", "SWAP", "GET_INDEX", "SET_INDEX", "SAY",
                    "PUSH_SCOPE", "POP_SCOPE", "MAKE_ITER", "RETURN", "THROW", "POP_TRY", "BEGIN_FINALLY", "END_FINALLY"):
            ok = arg is None
        _require(ok, f"invalid {op} operand at instruction {i}")


def load_bytecode(path: str) -> CodeObject:
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_RVTC_BYTES + 1)
        _require(len(raw) <= MAX_RVTC_BYTES, "file exceeds 16 MiB limit")
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict) or payload.get("magic") != RVTC_MAGIC:
            raise RivetError(f"`{path}` is not a valid Rivet bytecode (.rvtc) file")
        if type(payload.get("version")) is not int or payload["version"] != RVTC_FORMAT_VERSION:
            raise RivetError(
                f"Incompatible .rvtc format version {payload.get('version')!r} (expected {RVTC_FORMAT_VERSION}). Recompile from .rvt source."
            )
        _validate_code(payload["code"])
        return decode_code(payload["code"])
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, IndexError, RecursionError, OverflowError) as exc:
        raise RivetError(f"Failed to load compiled bytecode `{path}`: invalid or unreadable .rvtc ({type(exc).__name__})") from None
