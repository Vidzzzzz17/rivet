"""Standard library built-in functions for Rivet."""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List

from .errors import RivetRuntimeError, SourceSpan
from .runtime import (
    RivetBuiltin,
    RivetMap,
    RivetRange,
    format_value,
    is_number,
    is_truthy,
    type_name,
    values_equal,
)


def _arity(name: str, args: List[Any], expected: int, span: SourceSpan, source: str) -> None:
    if len(args) != expected:
        raise RivetRuntimeError(
            f"`{name}()` expects {expected} argument(s), got {len(args)}",
            span=span,
            source=source,
        )


def _arity_range(
    name: str, args: List[Any], lo: int, hi: int, span: SourceSpan, source: str
) -> None:
    if not (lo <= len(args) <= hi):
        raise RivetRuntimeError(
            f"`{name}()` expects {lo}..{hi} argument(s), got {len(args)}",
            span=span,
            source=source,
        )


def _expect_number(name: str, val: Any, span: SourceSpan, source: str) -> float:
    if not is_number(val):
        raise RivetRuntimeError(
            f"`{name}()` expects a number, got `{type_name(val)}`",
            span=span,
            source=source,
        )
    return val


def _expect_int(name: str, val: Any, span: SourceSpan, source: str) -> int:
    if not (isinstance(val, int) and not isinstance(val, bool)):
        raise RivetRuntimeError(
            f"`{name}()` expects an int, got `{type_name(val)}`",
            span=span,
            source=source,
        )
    return val


def _expect_str(name: str, val: Any, span: SourceSpan, source: str) -> str:
    if not isinstance(val, str):
        raise RivetRuntimeError(
            f"`{name}()` expects a string, got `{type_name(val)}`",
            span=span,
            source=source,
        )
    return val


def _expect_list(name: str, val: Any, span: SourceSpan, source: str) -> List[Any]:
    if not isinstance(val, list):
        raise RivetRuntimeError(
            f"`{name}()` expects a list, got `{type_name(val)}`",
            span=span,
            source=source,
        )
    return val


def _expect_map(name: str, val: Any, span: SourceSpan, source: str) -> RivetMap:
    if not isinstance(val, RivetMap):
        raise RivetRuntimeError(
            f"`{name}()` expects a map, got `{type_name(val)}`",
            span=span,
            source=source,
        )
    return val


def create_builtins() -> Dict[str, RivetBuiltin]:
    """Build and return the dictionary of built-in Rivet functions."""

    def b_len(args: List[Any], span: SourceSpan, source: str) -> int:
        _arity("len", args, 1, span, source)
        val = args[0]
        if isinstance(val, RivetRange):
            return val.length()
        if isinstance(val, (str, list, RivetMap)):
            return len(val)
        raise RivetRuntimeError(
            f"`len()` does not support type `{type_name(val)}`",
            span=span,
            source=source,
        )

    def b_type(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity("type", args, 1, span, source)
        return type_name(args[0])

    def b_str(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity("str", args, 1, span, source)
        return format_value(args[0])

    def b_int(args: List[Any], span: SourceSpan, source: str) -> int:
        _arity("int", args, 1, span, source)
        val = args[0]
        if isinstance(val, bool):
            return 1 if val else 0
        if isinstance(val, int):
            return val
        if isinstance(val, float):
            return int(val)
        if isinstance(val, str):
            try:
                return int(val.strip())
            except ValueError:
                raise RivetRuntimeError(
                    f"Cannot convert string {val!r} to int",
                    span=span,
                    source=source,
                )
        raise RivetRuntimeError(
            f"Cannot convert `{type_name(val)}` to int",
            span=span,
            source=source,
        )

    def b_float(args: List[Any], span: SourceSpan, source: str) -> float:
        _arity("float", args, 1, span, source)
        val = args[0]
        if isinstance(val, bool):
            return 1.0 if val else 0.0
        if is_number(val):
            return float(val)
        if isinstance(val, str):
            try:
                return float(val.strip())
            except ValueError:
                raise RivetRuntimeError(
                    f"Cannot convert string {val!r} to float",
                    span=span,
                    source=source,
                )
        raise RivetRuntimeError(
            f"Cannot convert `{type_name(val)}` to float",
            span=span,
            source=source,
        )

    def b_bool(args: List[Any], span: SourceSpan, source: str) -> bool:
        _arity("bool", args, 1, span, source)
        return is_truthy(args[0])

    def b_abs(args: List[Any], span: SourceSpan, source: str) -> Any:
        _arity("abs", args, 1, span, source)
        return abs(_expect_number("abs", args[0], span, source))

    def b_min(args: List[Any], span: SourceSpan, source: str) -> Any:
        if len(args) == 1 and isinstance(args[0], list):
            if not args[0]:
                raise RivetRuntimeError("`min()` called on empty list", span=span, source=source)
            items = args[0]
        elif args:
            items = args
        else:
            raise RivetRuntimeError("`min()` expects at least 1 argument", span=span, source=source)
        best = items[0]
        for item in items[1:]:
            if not ((is_number(best) and is_number(item)) or (isinstance(best, str) and isinstance(item, str))):
                raise RivetRuntimeError(
                    f"`min()` cannot compare `{type_name(best)}` and `{type_name(item)}`",
                    span=span,
                    source=source,
                )
            if item < best:
                best = item
        return best

    def b_max(args: List[Any], span: SourceSpan, source: str) -> Any:
        if len(args) == 1 and isinstance(args[0], list):
            if not args[0]:
                raise RivetRuntimeError("`max()` called on empty list", span=span, source=source)
            items = args[0]
        elif args:
            items = args
        else:
            raise RivetRuntimeError("`max()` expects at least 1 argument", span=span, source=source)
        best = items[0]
        for item in items[1:]:
            if not ((is_number(best) and is_number(item)) or (isinstance(best, str) and isinstance(item, str))):
                raise RivetRuntimeError(
                    f"`max()` cannot compare `{type_name(best)}` and `{type_name(item)}`",
                    span=span,
                    source=source,
                )
            if item > best:
                best = item
        return best

    def b_floor(args: List[Any], span: SourceSpan, source: str) -> int:
        _arity("floor", args, 1, span, source)
        return math.floor(_expect_number("floor", args[0], span, source))

    def b_ceil(args: List[Any], span: SourceSpan, source: str) -> int:
        _arity("ceil", args, 1, span, source)
        return math.ceil(_expect_number("ceil", args[0], span, source))

    def b_round(args: List[Any], span: SourceSpan, source: str) -> Any:
        _arity_range("round", args, 1, 2, span, source)
        num = _expect_number("round", args[0], span, source)
        if len(args) == 1:
            return round(num)
        ndigits = _expect_int("round", args[1], span, source)
        return round(num, ndigits)

    def b_sqrt(args: List[Any], span: SourceSpan, source: str) -> float:
        _arity("sqrt", args, 1, span, source)
        num = _expect_number("sqrt", args[0], span, source)
        if num < 0:
            raise RivetRuntimeError(
                f"`sqrt()` cannot take negative number {num}",
                span=span,
                source=source,
            )
        return math.sqrt(num)

    def b_range(args: List[Any], span: SourceSpan, source: str) -> RivetRange:
        _arity_range("range", args, 1, 3, span, source)
        if len(args) == 1:
            return RivetRange(0, _expect_int("range", args[0], span, source))
        if len(args) == 2:
            return RivetRange(
                _expect_int("range", args[0], span, source),
                _expect_int("range", args[1], span, source),
            )
        step = _expect_int("range", args[2], span, source)
        if step == 0:
            raise RivetRuntimeError("`range()` step cannot be 0", span=span, source=source)
        return RivetRange(
            _expect_int("range", args[0], span, source),
            _expect_int("range", args[1], span, source),
            step,
        )

    def b_push(args: List[Any], span: SourceSpan, source: str) -> List[Any]:
        _arity("push", args, 2, span, source)
        lst = _expect_list("push", args[0], span, source)
        lst.append(args[1])
        return lst

    def b_pop(args: List[Any], span: SourceSpan, source: str) -> Any:
        _arity_range("pop", args, 1, 2, span, source)
        lst = _expect_list("pop", args[0], span, source)
        if not lst:
            raise RivetRuntimeError("Cannot `pop()` from an empty list", span=span, source=source)
        if len(args) == 1:
            return lst.pop()
        idx = _expect_int("pop", args[1], span, source)
        if idx < -len(lst) or idx >= len(lst):
            raise RivetRuntimeError(
                f"`pop()` index {idx} out of range for list of length {len(lst)}",
                span=span,
                source=source,
            )
        return lst.pop(idx)

    def b_contains(args: List[Any], span: SourceSpan, source: str) -> bool:
        _arity("contains", args, 2, span, source)
        col, item = args[0], args[1]
        if isinstance(col, list):
            return any(values_equal(el, item) for el in col)
        if isinstance(col, RivetMap):
            return col.has_key(item)
        if isinstance(col, str):
            if not isinstance(item, str):
                raise RivetRuntimeError(
                    f"`contains()` on string expects string needle, got `{type_name(item)}`",
                    span=span,
                    source=source,
                )
            return item in col
        if isinstance(col, RivetRange):
            return item in col
        raise RivetRuntimeError(
            f"`contains()` does not support type `{type_name(col)}`",
            span=span,
            source=source,
        )

    def b_keys(args: List[Any], span: SourceSpan, source: str) -> List[Any]:
        _arity("keys", args, 1, span, source)
        return _expect_map("keys", args[0], span, source).keys()

    def b_values(args: List[Any], span: SourceSpan, source: str) -> List[Any]:
        _arity("values", args, 1, span, source)
        return _expect_map("values", args[0], span, source).values()

    def b_slice(args: List[Any], span: SourceSpan, source: str) -> Any:
        _arity_range("slice", args, 2, 3, span, source)
        seq = args[0]
        if not isinstance(seq, (str, list)):
            raise RivetRuntimeError(
                f"`slice()` expects a list or string, got `{type_name(seq)}`",
                span=span,
                source=source,
            )
        start = _expect_int("slice", args[1], span, source)
        if len(args) == 2:
            return seq[start:]
        end = _expect_int("slice", args[2], span, source)
        return seq[start:end]

    def b_upper(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity("upper", args, 1, span, source)
        return _expect_str("upper", args[0], span, source).upper()

    def b_lower(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity("lower", args, 1, span, source)
        return _expect_str("lower", args[0], span, source).lower()

    def b_trim(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity("trim", args, 1, span, source)
        return _expect_str("trim", args[0], span, source).strip()

    def b_split(args: List[Any], span: SourceSpan, source: str) -> List[str]:
        _arity_range("split", args, 1, 2, span, source)
        text = _expect_str("split", args[0], span, source)
        if len(args) == 1:
            return text.split()
        sep = _expect_str("split", args[1], span, source)
        if sep == "":
            return list(text)
        return text.split(sep)

    def b_join(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity_range("join", args, 1, 2, span, source)
        items = _expect_list("join", args[0], span, source)
        sep = _expect_str("join", args[1], span, source) if len(args) == 2 else ""
        return sep.join(format_value(item) for item in items)

    def b_replace(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity("replace", args, 3, span, source)
        return _expect_str("replace", args[0], span, source).replace(
            _expect_str("replace", args[1], span, source),
            _expect_str("replace", args[2], span, source),
        )

    def b_starts_with(args: List[Any], span: SourceSpan, source: str) -> bool:
        _arity("starts_with", args, 2, span, source)
        return _expect_str("starts_with", args[0], span, source).startswith(
            _expect_str("starts_with", args[1], span, source)
        )

    def b_ends_with(args: List[Any], span: SourceSpan, source: str) -> bool:
        _arity("ends_with", args, 2, span, source)
        return _expect_str("ends_with", args[0], span, source).endswith(
            _expect_str("ends_with", args[1], span, source)
        )

    def b_input(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity_range("input", args, 0, 1, span, source)
        prompt = format_value(args[0]) if args else ""
        return input(prompt)

    def b_assert(args: List[Any], span: SourceSpan, source: str) -> None:
        _arity_range("assert", args, 1, 2, span, source)
        cond = args[0]
        if not isinstance(cond, bool):
            raise RivetRuntimeError(
                f"`assert()` expects a bool, got `{type_name(cond)}`",
                span=span,
                source=source,
            )
        if not cond:
            msg = format_value(args[1]) if len(args) == 2 else "assertion failed"
            raise RivetRuntimeError(f"Assertion failed: {msg}", span=span, source=source)
        return None

    entries: Dict[str, Callable[[List[Any], SourceSpan, str], Any]] = {
        "len": b_len,
        "type": b_type,
        "str": b_str,
        "int": b_int,
        "float": b_float,
        "bool": b_bool,
        "abs": b_abs,
        "min": b_min,
        "max": b_max,
        "floor": b_floor,
        "ceil": b_ceil,
        "round": b_round,
        "sqrt": b_sqrt,
        "range": b_range,
        "push": b_push,
        "pop": b_pop,
        "contains": b_contains,
        "keys": b_keys,
        "values": b_values,
        "slice": b_slice,
        "upper": b_upper,
        "lower": b_lower,
        "trim": b_trim,
        "split": b_split,
        "join": b_join,
        "replace": b_replace,
        "starts_with": b_starts_with,
        "ends_with": b_ends_with,
        "input": b_input,
        "assert": b_assert,
    }
    return {name: RivetBuiltin(name=name, func=fn) for name, fn in entries.items()}
