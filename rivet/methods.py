"""Shared attribute lookup & built-in methods for strings, lists, maps, structs, and modules."""

from __future__ import annotations

import difflib
from typing import Any, Callable, List

from .errors import RivetRuntimeError, SourceSpan
from .runtime import (
    RivetBoundMethod,
    RivetBuiltin,
    RivetInstance,
    RivetMap,
    RivetModule,
    format_value,
    is_truthy,
    type_name,
    values_equal,
)


def _arity(name: str, args: List[Any], n: int, span: SourceSpan, source: str) -> None:
    if len(args) != n:
        raise RivetRuntimeError(f"`{name}()` expects {n} argument(s), got {len(args)}", span=span, source=source)


def _arity_range(name: str, args: List[Any], lo: int, hi: int, span: SourceSpan, source: str) -> None:
    if not (lo <= len(args) <= hi):
        raise RivetRuntimeError(f"`{name}()` expects {lo}..{hi} argument(s), got {len(args)}", span=span, source=source)


def _expect_str(name: str, val: Any, span: SourceSpan, source: str) -> str:
    if not isinstance(val, str):
        raise RivetRuntimeError(f"`{name}()` expects a string, got `{type_name(val)}`", span=span, source=source)
    return val


def _expect_int(name: str, val: Any, span: SourceSpan, source: str) -> int:
    if not (isinstance(val, int) and not isinstance(val, bool)):
        raise RivetRuntimeError(f"`{name}()` expects an int, got `{type_name(val)}`", span=span, source=source)
    return val


def _hint_attr(name: str, candidates: List[str]) -> str | None:
    matches = difflib.get_close_matches(name, candidates, n=1, cutoff=0.6)
    return f"Did you mean `{matches[0]}`?" if matches else None


def get_attribute(
    target: Any,
    name: str,
    call_fn: Callable[[Any, List[Any], SourceSpan], Any],
    span: SourceSpan,
    source: str,
) -> Any:
    """Resolve ``target.name`` for instances, modules, maps, strings, and lists."""
    if isinstance(target, RivetInstance):
        target.validate()
        if name in target.fields:
            return target.fields[name]
        if name in target.struct.methods:
            return RivetBoundMethod(instance=target, method=target.struct.methods[name])
        all_names = list(target.fields.keys()) + list(target.struct.methods.keys())
        raise RivetRuntimeError(
            f"`{target.struct.name}` has no field or method `{name}`",
            span=span,
            source=source,
            hint=_hint_attr(name, all_names),
        )

    if isinstance(target, RivetModule):
        if name in target.exports:
            return target.exports[name]
        raise RivetRuntimeError(
            f"Module `{target.name}` has no export `{name}`",
            span=span,
            source=source,
            hint=_hint_attr(name, list(target.exports.keys())),
        )

    if isinstance(target, RivetMap):
        method = _map_method(target, name)
        if method is not None:
            return method
        if target.has_key(name):
            return target.get(name)
        str_keys = [k for k in target.keys() if isinstance(k, str)]
        map_methods = ["keys", "values", "len", "contains", "get", "items"]
        raise RivetRuntimeError(
            f"Map has no key or method `{name}`",
            span=span,
            source=source,
            hint=_hint_attr(name, str_keys + map_methods),
        )

    if isinstance(target, str):
        method = _string_method(target, name)
        if method is not None:
            return method
        str_methods = ["len", "upper", "lower", "trim", "split", "replace", "starts_with", "ends_with", "contains", "find", "slice", "repeat"]
        raise RivetRuntimeError(
            f"String has no method `{name}`",
            span=span,
            source=source,
            hint=_hint_attr(name, str_methods),
        )

    if isinstance(target, list):
        method = _list_method(target, name, call_fn)
        if method is not None:
            return method
        list_methods = ["len", "push", "pop", "contains", "join", "reverse", "sort", "slice", "map", "filter", "reduce", "clear"]
        raise RivetRuntimeError(
            f"List has no method `{name}`",
            span=span,
            source=source,
            hint=_hint_attr(name, list_methods),
        )

    raise RivetRuntimeError(
        f"Type `{type_name(target)}` has no attribute `{name}`",
        span=span,
        source=source,
    )


def set_attribute(target: Any, name: str, value: Any, span: SourceSpan, source: str) -> None:
    if isinstance(target, RivetInstance):
        with target.mutation():
            target.fields[name] = value
        return
    if isinstance(target, RivetMap):
        target.set(name, value, span=span, source=source)
        return
    raise RivetRuntimeError(
        f"Cannot set attribute `{name}` on type `{type_name(target)}`",
        span=span,
        source=source,
    )


def _string_method(s: str, name: str) -> RivetBuiltin | None:
    if name == "len":
        return RivetBuiltin("string.len", lambda a, sp, sr: (_arity("len", a, 0, sp, sr), len(s))[1])
    if name == "upper":
        return RivetBuiltin("string.upper", lambda a, sp, sr: (_arity("upper", a, 0, sp, sr), s.upper())[1])
    if name == "lower":
        return RivetBuiltin("string.lower", lambda a, sp, sr: (_arity("lower", a, 0, sp, sr), s.lower())[1])
    if name == "trim":
        return RivetBuiltin("string.trim", lambda a, sp, sr: (_arity("trim", a, 0, sp, sr), s.strip())[1])
    if name == "split":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> List[str]:
            _arity_range("split", a, 0, 1, sp, sr)
            if not a:
                return s.split()
            sep = _expect_str("split", a[0], sp, sr)
            return list(s) if sep == "" else s.split(sep)
        return RivetBuiltin("string.split", impl)
    if name == "replace":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> str:
            _arity("replace", a, 2, sp, sr)
            return s.replace(_expect_str("replace", a[0], sp, sr), _expect_str("replace", a[1], sp, sr))
        return RivetBuiltin("string.replace", impl)
    if name == "starts_with":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> bool:
            _arity("starts_with", a, 1, sp, sr)
            return s.startswith(_expect_str("starts_with", a[0], sp, sr))
        return RivetBuiltin("string.starts_with", impl)
    if name == "ends_with":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> bool:
            _arity("ends_with", a, 1, sp, sr)
            return s.endswith(_expect_str("ends_with", a[0], sp, sr))
        return RivetBuiltin("string.ends_with", impl)
    if name == "contains":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> bool:
            _arity("contains", a, 1, sp, sr)
            return _expect_str("contains", a[0], sp, sr) in s
        return RivetBuiltin("string.contains", impl)
    if name == "find":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> int:
            _arity("find", a, 1, sp, sr)
            return s.find(_expect_str("find", a[0], sp, sr))
        return RivetBuiltin("string.find", impl)
    if name == "slice":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> str:
            _arity_range("slice", a, 1, 2, sp, sr)
            start = _expect_int("slice", a[0], sp, sr)
            return s[start:] if len(a) == 1 else s[start:_expect_int("slice", a[1], sp, sr)]
        return RivetBuiltin("string.slice", impl)
    if name == "repeat":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> str:
            _arity("repeat", a, 1, sp, sr)
            return s * max(0, _expect_int("repeat", a[0], sp, sr))
        return RivetBuiltin("string.repeat", impl)
    return None


def _list_method(
    lst: List[Any],
    name: str,
    call_fn: Callable[[Any, List[Any], SourceSpan], Any],
) -> RivetBuiltin | None:
    if name == "len":
        return RivetBuiltin("list.len", lambda a, sp, sr: (_arity("len", a, 0, sp, sr), len(lst))[1])
    if name == "push":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> List[Any]:
            _arity("push", a, 1, sp, sr)
            lst.append(a[0])
            return lst
        return RivetBuiltin("list.push", impl)
    if name == "pop":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> Any:
            _arity_range("pop", a, 0, 1, sp, sr)
            if not lst:
                raise RivetRuntimeError("Cannot `pop()` from an empty list", span=sp, source=sr)
            if not a:
                return lst.pop()
            idx = _expect_int("pop", a[0], sp, sr)
            if idx < -len(lst) or idx >= len(lst):
                raise RivetRuntimeError(f"`pop()` index {idx} out of range", span=sp, source=sr)
            return lst.pop(idx)
        return RivetBuiltin("list.pop", impl)
    if name == "contains":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> bool:
            _arity("contains", a, 1, sp, sr)
            return any(values_equal(el, a[0]) for el in lst)
        return RivetBuiltin("list.contains", impl)
    if name == "join":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> str:
            _arity_range("join", a, 0, 1, sp, sr)
            sep = _expect_str("join", a[0], sp, sr) if a else ""
            return sep.join(format_value(x) for x in lst)
        return RivetBuiltin("list.join", impl)
    if name == "reverse":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> List[Any]:
            _arity("reverse", a, 0, sp, sr)
            return list(reversed(lst))
        return RivetBuiltin("list.reverse", impl)
    if name == "sort":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> List[Any]:
            _arity("sort", a, 0, sp, sr)
            try:
                return sorted(lst)
            except TypeError as exc:
                raise RivetRuntimeError(f"Cannot sort list: {exc}", span=sp, source=sr)
        return RivetBuiltin("list.sort", impl)
    if name == "slice":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> List[Any]:
            _arity_range("slice", a, 1, 2, sp, sr)
            start = _expect_int("slice", a[0], sp, sr)
            return lst[start:] if len(a) == 1 else lst[start:_expect_int("slice", a[1], sp, sr)]
        return RivetBuiltin("list.slice", impl)
    if name == "map":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> List[Any]:
            _arity("map", a, 1, sp, sr)
            return [call_fn(a[0], [item], sp) for item in lst]
        return RivetBuiltin("list.map", impl)
    if name == "filter":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> List[Any]:
            _arity("filter", a, 1, sp, sr)
            return [item for item in lst if is_truthy(call_fn(a[0], [item], sp))]
        return RivetBuiltin("list.filter", impl)
    if name == "reduce":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> Any:
            _arity("reduce", a, 2, sp, sr)
            acc = a[0]
            for item in lst:
                acc = call_fn(a[1], [acc, item], sp)
            return acc
        return RivetBuiltin("list.reduce", impl)
    if name == "clear":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> List[Any]:
            _arity("clear", a, 0, sp, sr)
            lst.clear()
            return lst
        return RivetBuiltin("list.clear", impl)
    return None


def _map_method(m: RivetMap, name: str) -> RivetBuiltin | None:
    if name == "keys":
        return RivetBuiltin("map.keys", lambda a, sp, sr: (_arity("keys", a, 0, sp, sr), m.keys())[1])
    if name == "values":
        return RivetBuiltin("map.values", lambda a, sp, sr: (_arity("values", a, 0, sp, sr), m.values())[1])
    if name == "len":
        return RivetBuiltin("map.len", lambda a, sp, sr: (_arity("len", a, 0, sp, sr), len(m))[1])
    if name == "contains":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> bool:
            _arity("contains", a, 1, sp, sr)
            return m.has_key(a[0])
        return RivetBuiltin("map.contains", impl)
    if name == "get":
        def impl(a: List[Any], sp: SourceSpan, sr: str) -> Any:
            _arity_range("get", a, 1, 2, sp, sr)
            if m.has_key(a[0]):
                return m.get(a[0])
            return a[1] if len(a) == 2 else None
        return RivetBuiltin("map.get", impl)
    if name == "items":
        return RivetBuiltin("map.items", lambda a, sp, sr: (_arity("items", a, 0, sp, sr), [[k, v] for k, v in m.items()])[1])
    return None
