"""Core runtime types, environment scoping, equality, and formatting for Rivet."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import difflib
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from .ast_nodes import ContractClause, Param, Stmt
from .errors import RivetRuntimeError, SourceSpan


# ---------------------------------------------------------------------------
# Internal control-flow signals
# ---------------------------------------------------------------------------


class ReturnSignal(Exception):
    def __init__(self, value: Any, span: SourceSpan) -> None:
        self.value = value
        self.span = span


class BreakSignal(Exception):
    def __init__(self, span: SourceSpan) -> None:
        self.span = span


class ContinueSignal(Exception):
    def __init__(self, span: SourceSpan) -> None:
        self.span = span


# ---------------------------------------------------------------------------
# Type predicates & helpers
# ---------------------------------------------------------------------------


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def type_name(value: Any) -> str:
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "list"
    if isinstance(value, RivetMap):
        return "map"
    if isinstance(value, RivetRange):
        return "range"
    if isinstance(value, RivetStruct):
        return "struct"
    if isinstance(value, RivetInstance):
        return value.struct.name
    if isinstance(value, RivetModule):
        return "module"
    if isinstance(value, (RivetFunction, RivetBuiltin, RivetBoundMethod)):
        return "fn"
    return type(value).__name__


def is_truthy(value: Any) -> bool:
    if value is None or value is False:
        return False
    if is_number(value):
        return value != 0
    if isinstance(value, (str, list)):
        return len(value) > 0
    if isinstance(value, RivetRange):
        return value.length() > 0
    if isinstance(value, RivetMap):
        return len(value) > 0
    return True


# Bound structural recursion before Python's own stack limit. Repeated
# references are normal; a cycle is not a host-language exception.
MAX_VALUE_DEPTH = 100
MAX_RANGE_SLICE_ITEMS = 1_000_000


def _check_value_depth(depth: int) -> None:
    if depth > MAX_VALUE_DEPTH:
        raise RivetRuntimeError("Nested value exceeds the structural operation depth limit")


def values_equal(left: Any, right: Any) -> bool:
    seen = set()

    def equal(l: Any, r: Any, depth: int) -> bool:
        _check_value_depth(depth)
        if isinstance(l, bool) or isinstance(r, bool):
            return type(l) is type(r) and l == r
        if is_number(l) and is_number(r):
            return l == r
        if isinstance(l, RivetInstance):
            l.validate()
        if isinstance(r, RivetInstance) and r is not l:
            r.validate()
        if isinstance(l, (list, RivetMap, RivetInstance)):
            if l is r:
                return True
            if type(l) is not type(r):
                return False
            pair = (id(l), id(r))
            if pair in seen:
                return True
            seen.add(pair)
            if isinstance(l, list):
                return len(l) == len(r) and all(equal(x, y, depth + 1) for x, y in zip(l, r))
            if isinstance(l, RivetMap):
                return len(l) == len(r) and all(r.has_key(k) and equal(v, r.get(k), depth + 1) for k, v in l.items())
            return l.struct is r.struct and l.fields.keys() == r.fields.keys() and all(
                equal(v, r.fields[k], depth + 1) for k, v in l.fields.items())
        if isinstance(r, (list, RivetMap, RivetInstance)):
            return False
        if isinstance(l, RivetRange) and isinstance(r, RivetRange):
            return (l.start, l.stop, l.step) == (r.start, r.stop, r.step)
        # Callable and module objects carry environments, not value graphs.
        if isinstance(l, (RivetFunction, RivetBuiltin, RivetBoundMethod, RivetStruct, RivetModule)) or hasattr(l, "closure"):
            return l is r
        return l == r

    return equal(left, right, 0)


def format_value(value: Any, *, repr_strings: bool = False) -> str:
    active = set()

    def render(v: Any, quoted: bool, depth: int) -> str:
        _check_value_depth(depth)
        if v is None:
            return "none"
        if v is True:
            return "true"
        if v is False:
            return "false"
        if isinstance(v, str):
            return repr(v) if quoted else v
        if isinstance(v, (list, RivetMap, RivetInstance)):
            ident = id(v)
            if ident in active:
                return "<cycle>"
            active.add(ident)
            try:
                if isinstance(v, list):
                    return "[" + ", ".join(render(x, True, depth + 1) for x in v) + "]"
                if isinstance(v, RivetMap):
                    return "{" + ", ".join(f"{render(k, True, depth + 1)}: {render(x, True, depth + 1)}" for k, x in v.items()) + "}"
                v.validate()
                return v.struct.name + "{" + ", ".join(f"{k}: {render(x, True, depth + 1)}" for k, x in v.fields.items()) + "}"
            finally:
                active.remove(ident)
        if isinstance(v, RivetRange):
            if v.step == 1:
                return f"{v.start}..{v.stop}"
            return f"range({v.start}, {v.stop}, {v.step})"
        if isinstance(v, RivetStruct):
            return f"<struct {v.name}>"
        if isinstance(v, RivetModule):
            return f"<module {v.name}>"
        if isinstance(v, RivetBoundMethod):
            return f"<method {v.instance.struct.name}.{v.method.name}>"
        if isinstance(v, RivetFunction):
            return f"<fn {v.name}>"
        if isinstance(v, RivetBuiltin):
            return f"<builtin fn {v.name}>"
        return str(v)

    return render(value, repr_strings, 0)


def snapshot_value(value: Any) -> Any:
    """Snapshot old() values without losing cycles or shared references."""
    memo: Dict[int, Any] = {}

    def copy(v: Any, depth: int) -> Any:
        _check_value_depth(depth)
        if not isinstance(v, (list, RivetMap, RivetInstance)):
            return v
        ident = id(v)
        if ident in memo:
            return memo[ident]
        if isinstance(v, list):
            result: Any = []
            memo[ident] = result
            result.extend(copy(x, depth + 1) for x in v)
        elif isinstance(v, RivetMap):
            result = RivetMap()
            memo[ident] = result
            for k, x in v.items():
                result.set(k, copy(x, depth + 1))
        else:
            v.validate()
            result = RivetInstance(struct=v.struct)
            memo[ident] = result
            result.fields.update({k: copy(x, depth + 1) for k, x in v.fields.items()})
        return result

    return copy(value, 0)


def eval_binary_op(
    op: str,
    left: Any,
    right: Any,
    span: Optional[SourceSpan] = None,
    source: Optional[str] = None,
) -> Any:
    """Shared binary operator semantics for both the AST interpreter and bytecode VM."""
    if op == "==":
        return values_equal(left, right)
    if op == "!=":
        return not values_equal(left, right)

    if op == "..":
        if not (
            isinstance(left, int)
            and not isinstance(left, bool)
            and isinstance(right, int)
            and not isinstance(right, bool)
        ):
            raise RivetRuntimeError(
                f"Range `..` requires two ints, got `{type_name(left)}` and `{type_name(right)}`",
                span=span,
                source=source,
            )
        return RivetRange(left, right)

    if op == "+":
        if is_number(left) and is_number(right):
            return left + right
        if isinstance(left, str) and isinstance(right, str):
            return left + right
        if isinstance(left, list) and isinstance(right, list):
            return left + right
        raise RivetRuntimeError(
            f"Operator `+` cannot combine `{type_name(left)}` and `{type_name(right)}`",
            span=span,
            source=source,
            hint='Use string interpolation like "{a}{b}" to mix types in a string.',
        )

    if op in ("-", "*", "/", "%"):
        if not (is_number(left) and is_number(right)):
            raise RivetRuntimeError(
                f"Operator `{op}` expects numbers, got `{type_name(left)}` and `{type_name(right)}`",
                span=span,
                source=source,
            )
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if op == "/":
            if right == 0:
                raise RivetRuntimeError(
                    "Division by zero",
                    span=span,
                    source=source,
                    hint='Guard this function with `requires b != 0 "cannot divide by zero"`.',
                )
            return left / right
        if right == 0:
            raise RivetRuntimeError("Modulo by zero", span=span, source=source)
        return left % right

    if op in ("<", "<=", ">", ">="):
        if (is_number(left) and is_number(right)) or (
            isinstance(left, str) and isinstance(right, str)
        ):
            if op == "<":
                return left < right
            if op == "<=":
                return left <= right
            if op == ">":
                return left > right
            return left >= right
        raise RivetRuntimeError(
            f"Operator `{op}` cannot compare `{type_name(left)}` and `{type_name(right)}`",
            span=span,
            source=source,
        )

    raise RivetRuntimeError(f"Unknown binary operator `{op}`", span=span, source=source)


def eval_unary_op(
    op: str,
    val: Any,
    span: Optional[SourceSpan] = None,
    source: Optional[str] = None,
) -> Any:
    if op == "not":
        return not is_truthy(val)
    if op == "-":
        if not is_number(val):
            raise RivetRuntimeError(
                f"Unary `-` expects a number, got `{type_name(val)}`",
                span=span,
                source=source,
            )
        return -val
    if op == "+":
        if not is_number(val):
            raise RivetRuntimeError(
                f"Unary `+` expects a number, got `{type_name(val)}`",
                span=span,
                source=source,
            )
        return +val
    raise RivetRuntimeError(f"Unknown unary operator `{op}`", span=span, source=source)


def eval_index(
    target: Any,
    index: Any,
    span: Optional[SourceSpan] = None,
    source: Optional[str] = None,
) -> Any:
    if isinstance(target, RivetMap):
        return target.get(index, span=span, source=source)
    if isinstance(target, (list, str, RivetRange)):
        if isinstance(index, RivetRange):
            if isinstance(target, RivetRange):
                selected = target._range[index.start : index.stop : index.step]
                selected_range = RivetRange(selected.start, selected.stop, selected.step)
                if selected_range.length() > MAX_RANGE_SLICE_ITEMS:
                    raise RivetRuntimeError(
                        f"Range slice exceeds {MAX_RANGE_SLICE_ITEMS} materialized elements",
                        span=span, source=source)
                return list(selected_range)
            return target[index.start : index.stop : index.step]
        if not (isinstance(index, int) and not isinstance(index, bool)):
            raise RivetRuntimeError(
                f"Index for `{type_name(target)}` must be an int or range, got `{type_name(index)}`",
                span=span,
                source=source,
            )
        length = target.length() if isinstance(target, RivetRange) else len(target)
        if index < -length or index >= length:
            raise RivetRuntimeError(
                f"Index {index} out of bounds for `{type_name(target)}` of length {length}",
                span=span,
                source=source,
            )
        return target[index]
    raise RivetRuntimeError(
        f"Type `{type_name(target)}` does not support indexing",
        span=span,
        source=source,
    )


def assign_index(
    target: Any,
    index: Any,
    value: Any,
    span: Optional[SourceSpan] = None,
    source: Optional[str] = None,
) -> None:
    if isinstance(target, RivetMap):
        target.set(index, value, span=span, source=source)
        return
    if isinstance(target, list):
        if not (isinstance(index, int) and not isinstance(index, bool)):
            raise RivetRuntimeError(
                f"List index must be an int, got `{type_name(index)}`",
                span=span,
                source=source,
            )
        if index < -len(target) or index >= len(target):
            raise RivetRuntimeError(
                f"List index {index} out of bounds for length {len(target)}",
                span=span,
                source=source,
            )
        target[index] = value
        return
    raise RivetRuntimeError(
        f"Cannot assign by index on type `{type_name(target)}`",
        span=span,
        source=source,
        hint="Only lists and maps support index assignment.",
    )


def make_error_map(exc: RivetRuntimeError) -> "RivetMap":
    """Convert a runtime/contract/thrown error into a Rivet map for ``catch`` blocks."""
    from .errors import UserThrownError

    m = RivetMap()
    m.set("kind", exc.kind)
    m.set("message", exc.message)
    if exc.span is not None:
        m.set("file", exc.span.filename)
        m.set("line", exc.span.line)
        m.set("col", exc.span.col)
    else:
        m.set("file", "<unknown>")
        m.set("line", 0)
        m.set("col", 0)
    if isinstance(exc, UserThrownError):
        m.set("value", exc.value)
    return m


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


def _map_key_tag(
    key: Any, span: Optional[SourceSpan] = None, source: Optional[str] = None
) -> Tuple[str, Any]:
    if key is None:
        return ("none", None)
    if isinstance(key, bool):
        return ("bool", key)
    if isinstance(key, (int, float)):
        return ("num", key)
    if isinstance(key, str):
        return ("str", key)
    raise RivetRuntimeError(
        f"Map key of type `{type_name(key)}` is not hashable",
        span=span,
        source=source,
        hint="Use string, int, float, bool, or none as map keys.",
    )


class RivetMap:
    """Insertion-ordered map that keeps ``bool`` and ``int`` keys distinct."""

    def __init__(self, pairs: Optional[List[Tuple[Any, Any]]] = None) -> None:
        self._data: Dict[Tuple[str, Any], Tuple[Any, Any]] = {}
        if pairs:
            for k, v in pairs:
                self.set(k, v)

    def set(
        self,
        key: Any,
        value: Any,
        span: Optional[SourceSpan] = None,
        source: Optional[str] = None,
    ) -> None:
        tag = _map_key_tag(key, span=span, source=source)
        self._data[tag] = (key, value)

    def get(
        self, key: Any, span: Optional[SourceSpan] = None, source: Optional[str] = None
    ) -> Any:
        tag = _map_key_tag(key, span=span, source=source)
        if tag not in self._data:
            raise RivetRuntimeError(
                f"Key {format_value(key, repr_strings=True)} not found in map",
                span=span,
                source=source,
            )
        return self._data[tag][1]

    def has_key(self, key: Any) -> bool:
        try:
            tag = _map_key_tag(key)
        except RivetRuntimeError:
            return False
        return tag in self._data

    def keys(self) -> List[Any]:
        return [k for k, _ in self._data.values()]

    def values(self) -> List[Any]:
        return [v for _, v in self._data.values()]

    def items(self) -> List[Tuple[Any, Any]]:
        return list(self._data.values())

    def __len__(self) -> int:
        return len(self._data)

    def __iter__(self) -> Iterator[Any]:
        for k, _ in self._data.values():
            yield k

    def __repr__(self) -> str:
        return format_value(self, repr_strings=True)


class RivetRange:
    """Exclusive integer range produced by ``a..b`` or ``range(...)``."""

    def __init__(self, start: int, stop: int, step: int = 1) -> None:
        if step == 0:
            raise RivetRuntimeError("Range step cannot be 0")
        self.start = start
        self.stop = stop
        self.step = step
        self._range = range(start, stop, step)

    def __iter__(self) -> Iterator[int]:
        return iter(self._range)

    def length(self) -> int:
        if self.step > 0:
            return max(0, (self.stop - self.start + self.step - 1) // self.step)
        step = -self.step
        return max(0, (self.start - self.stop + step - 1) // step)

    def __len__(self) -> int:
        # Python's length protocol is limited to ssize_t. Rivet language
        # operations use length() directly and retain arbitrary precision.
        return self.length()

    def __contains__(self, item: object) -> bool:
        if not is_number(item):
            return False
        if isinstance(item, float):
            if not item.is_integer():
                return False
            item = int(item)
        return item in self._range

    def __getitem__(self, index: int) -> int:
        return self._range[index]

    def __repr__(self) -> str:
        return format_value(self)


@dataclass
class RivetFunction:
    name: str
    params: List[Param]
    contracts: List[ContractClause]
    body: List[Stmt]
    closure: "Environment"
    span: SourceSpan
    source: str


@dataclass
class RivetBuiltin:
    name: str
    func: Callable[[List[Any], SourceSpan, str], Any]


@dataclass
class RivetStruct:
    name: str
    invariants: List[ContractClause]
    methods: Dict[str, Any]  # str -> RivetFunction or CompiledFunction
    span: SourceSpan
    source: str


@dataclass
class RivetInstance:
    struct: RivetStruct
    fields: Dict[str, Any] = field(default_factory=dict)
    _validator: Optional[Callable[["RivetInstance"], None]] = field(default=None, repr=False, compare=False)
    _mutation_depth: int = field(default=0, init=False, repr=False, compare=False)
    _checking: bool = field(default=False, init=False, repr=False, compare=False)

    def validate(self) -> None:
        if self._validator is None or self._mutation_depth or self._checking:
            return
        self._checking = True
        try:
            self._validator(self)
        finally:
            self._checking = False

    @contextmanager
    def mutation(self, *, constructing: bool = False):
        # Nested methods share one mutation boundary. A failed boundary rolls
        # back direct field bindings, not side effects on aliased objects.
        if self._checking:
            raise RivetRuntimeError("Cannot mutate an instance while checking its invariant")
        outer = self._mutation_depth == 0 and self._validator is not None
        if outer and not constructing:
            self.validate()
        prior = dict(self.fields) if outer else None
        self._mutation_depth += 1
        try:
            try:
                yield
            finally:
                self._mutation_depth -= 1
            if outer:
                self.validate()
        except BaseException:
            if prior is not None:
                self.fields.clear()
                self.fields.update(prior)
            raise


@dataclass
class RivetBoundMethod:
    instance: RivetInstance
    method: Any  # RivetFunction or CompiledFunction


@dataclass
class RivetModule:
    name: str
    exports: Dict[str, Any] = field(default_factory=dict)
    path: Optional[str] = None


# ---------------------------------------------------------------------------
# Lexical environment
# ---------------------------------------------------------------------------


class Environment:
    """Lexically scoped variable environment."""

    def __init__(self, parent: Optional["Environment"] = None) -> None:
        self.parent = parent
        self.values: Dict[str, Any] = {}

    def define(self, name: str, value: Any) -> None:
        self.values[name] = value

    def _suggest(self, name: str) -> Optional[str]:
        candidates: List[str] = []
        env: Optional[Environment] = self
        while env is not None:
            candidates.extend(env.values.keys())
            env = env.parent
        matches = difflib.get_close_matches(name, candidates, n=1, cutoff=0.6)
        return matches[0] if matches else None

    def get(
        self, name: str, span: Optional[SourceSpan] = None, source: Optional[str] = None
    ) -> Any:
        env: Optional[Environment] = self
        while env is not None:
            if name in env.values:
                return env.values[name]
            env = env.parent
        suggestion = self._suggest(name)
        hint = (
            f"Did you mean `{suggestion}`?"
            if suggestion
            else f"Declare `{name}` first with `let {name} = ...`."
        )
        raise RivetRuntimeError(
            f"Undefined variable `{name}`",
            span=span,
            source=source,
            hint=hint,
        )

    def assign(
        self,
        name: str,
        value: Any,
        span: Optional[SourceSpan] = None,
        source: Optional[str] = None,
    ) -> None:
        env: Optional[Environment] = self
        while env is not None:
            if name in env.values:
                env.values[name] = value
                return
            env = env.parent
        suggestion = self._suggest(name)
        hint = (
            f"Did you mean `{suggestion}`? (Or declare `{name}` with `let {name} = ...`.)"
            if suggestion
            else f"Declare `{name}` first with `let {name} = ...`."
        )
        raise RivetRuntimeError(
            f"Cannot assign to undeclared variable `{name}`",
            span=span,
            source=source,
            hint=hint,
        )

    def exists(self, name: str) -> bool:
        env: Optional[Environment] = self
        while env is not None:
            if name in env.values:
                return True
            env = env.parent
        return False
