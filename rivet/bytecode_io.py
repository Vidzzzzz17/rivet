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
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, separators=(",", ":"))


def load_bytecode(path: str) -> CodeObject:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise RivetError(f"Failed to load compiled bytecode `{path}`: {exc}")

    if not isinstance(payload, dict) or payload.get("magic") != RVTC_MAGIC:
        raise RivetError(f"`{path}` is not a valid Rivet bytecode (.rvtc) file")
    if payload.get("version") != RVTC_FORMAT_VERSION:
        raise RivetError(
            f"Incompatible .rvtc format version {payload.get('version')!r} (expected {RVTC_FORMAT_VERSION}). Recompile from .rvt source."
        )
    return decode_code(payload["code"])
