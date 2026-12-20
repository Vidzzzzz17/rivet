"""Built-in standard library modules for Rivet (zero third-party dependencies)."""

from __future__ import annotations

import datetime
import json as _json
import math as _math
import os
import random as _random
import re as _re
import sys as _sys
import time as _time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List

from .errors import RivetRuntimeError, SourceSpan
from .runtime import RivetBuiltin, RivetMap, RivetModule, format_value, is_number, type_name


def _arity(name: str, args: List[Any], n: int, span: SourceSpan, source: str) -> None:
    if len(args) != n:
        raise RivetRuntimeError(
            f"`{name}()` expects {n} argument(s), got {len(args)}", span=span, source=source
        )


def _arity_range(
    name: str, args: List[Any], lo: int, hi: int, span: SourceSpan, source: str
) -> None:
    if not (lo <= len(args) <= hi):
        raise RivetRuntimeError(
            f"`{name}()` expects {lo}..{hi} argument(s), got {len(args)}", span=span, source=source
        )


def _num(name: str, v: Any, span: SourceSpan, source: str) -> float:
    if not is_number(v):
        raise RivetRuntimeError(
            f"`{name}()` expects a number, got `{type_name(v)}`", span=span, source=source
        )
    return v


def _str(name: str, v: Any, span: SourceSpan, source: str) -> str:
    if not isinstance(v, str):
        raise RivetRuntimeError(
            f"`{name}()` expects a string, got `{type_name(v)}`", span=span, source=source
        )
    return v


def _int(name: str, v: Any, span: SourceSpan, source: str) -> int:
    if not (isinstance(v, int) and not isinstance(v, bool)):
        raise RivetRuntimeError(
            f"`{name}()` expects an int, got `{type_name(v)}`", span=span, source=source
        )
    return v


def _fn(name: str, fn: Callable[[List[Any], SourceSpan, str], Any]) -> RivetBuiltin:
    return RivetBuiltin(name=name, func=fn)


def _to_python(val: Any, span: SourceSpan, source: str) -> Any:
    if val is None or isinstance(val, (bool, int, float, str)):
        return val
    if isinstance(val, list):
        return [_to_python(x, span, source) for x in val]
    if isinstance(val, RivetMap):
        return {format_value(k): _to_python(v, span, source) for k, v in val.items()}
    raise RivetRuntimeError(
        f"Cannot serialize value of type `{type_name(val)}` to JSON",
        span=span,
        source=source,
    )


def _from_python(val: Any) -> Any:
    if val is None or isinstance(val, (bool, int, float, str)):
        return val
    if isinstance(val, list):
        return [_from_python(x) for x in val]
    if isinstance(val, dict):
        m = RivetMap()
        for k, v in val.items():
            m.set(k, _from_python(v))
        return m
    return str(val)


def _build_math() -> RivetModule:
    def clamp(args: List[Any], span: SourceSpan, source: str) -> Any:
        _arity("math.clamp", args, 3, span, source)
        x = _num("math.clamp", args[0], span, source)
        lo = _num("math.clamp", args[1], span, source)
        hi = _num("math.clamp", args[2], span, source)
        if lo > hi:
            raise RivetRuntimeError("`math.clamp()` min cannot exceed max", span=span, source=source)
        return max(lo, min(hi, x))

    def unary(name: str, op: Callable[[float], Any]) -> RivetBuiltin:
        def impl(args: List[Any], span: SourceSpan, source: str) -> Any:
            _arity(name, args, 1, span, source)
            try:
                return op(_num(name, args[0], span, source))
            except ValueError as exc:
                raise RivetRuntimeError(f"`{name}()` domain error: {exc}", span=span, source=source)
        return _fn(name, impl)

    def gcd_fn(args: List[Any], span: SourceSpan, source: str) -> int:
        _arity("math.gcd", args, 2, span, source)
        return _math.gcd(_int("math.gcd", args[0], span, source), _int("math.gcd", args[1], span, source))

    def lcm_fn(args: List[Any], span: SourceSpan, source: str) -> int:
        _arity("math.lcm", args, 2, span, source)
        return _math.lcm(_int("math.lcm", args[0], span, source), _int("math.lcm", args[1], span, source))

    def pow_fn(args: List[Any], span: SourceSpan, source: str) -> Any:
        _arity("math.pow", args, 2, span, source)
        return _math.pow(_num("math.pow", args[0], span, source), _num("math.pow", args[1], span, source))

    def atan2_fn(args: List[Any], span: SourceSpan, source: str) -> float:
        _arity("math.atan2", args, 2, span, source)
        return _math.atan2(_num("math.atan2", args[0], span, source), _num("math.atan2", args[1], span, source))

    return RivetModule(
        name="math",
        exports={
            "pi": _math.pi,
            "e": _math.e,
            "tau": _math.tau,
            "sin": unary("math.sin", _math.sin),
            "cos": unary("math.cos", _math.cos),
            "tan": unary("math.tan", _math.tan),
            "asin": unary("math.asin", _math.asin),
            "acos": unary("math.acos", _math.acos),
            "atan": unary("math.atan", _math.atan),
            "atan2": _fn("math.atan2", atan2_fn),
            "sqrt": unary("math.sqrt", _math.sqrt),
            "log": unary("math.log", _math.log),
            "log10": unary("math.log10", _math.log10),
            "exp": unary("math.exp", _math.exp),
            "pow": _fn("math.pow", pow_fn),
            "floor": unary("math.floor", _math.floor),
            "ceil": unary("math.ceil", _math.ceil),
            "abs": unary("math.abs", abs),
            "round": _fn("math.round", lambda a, sp, sr: round(_num("math.round", a[0], sp, sr), _int("math.round", a[1], sp, sr)) if len(a) == 2 else round(_num("math.round", a[0], sp, sr))),
            "clamp": _fn("math.clamp", clamp),
            "gcd": _fn("math.gcd", gcd_fn),
            "lcm": _fn("math.lcm", lcm_fn),
            "degrees": unary("math.degrees", _math.degrees),
            "radians": unary("math.radians", _math.radians),
        },
    )


def _build_fs() -> RivetModule:
    def read(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity("fs.read", args, 1, span, source)
        path = _str("fs.read", args[0], span, source)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return fh.read()
        except OSError as exc:
            raise RivetRuntimeError(f"Cannot read {path!r}: {exc}", span=span, source=source)

    def write(args: List[Any], span: SourceSpan, source: str) -> None:
        _arity("fs.write", args, 2, span, source)
        path = _str("fs.write", args[0], span, source)
        content = format_value(args[1])
        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(content)
        except OSError as exc:
            raise RivetRuntimeError(f"Cannot write {path!r}: {exc}", span=span, source=source)
        return None

    def append(args: List[Any], span: SourceSpan, source: str) -> None:
        _arity("fs.append", args, 2, span, source)
        path = _str("fs.append", args[0], span, source)
        content = format_value(args[1])
        try:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(content)
        except OSError as exc:
            raise RivetRuntimeError(f"Cannot append {path!r}: {exc}", span=span, source=source)
        return None

    def exists(args: List[Any], span: SourceSpan, source: str) -> bool:
        _arity("fs.exists", args, 1, span, source)
        return os.path.exists(_str("fs.exists", args[0], span, source))

    def is_file(args: List[Any], span: SourceSpan, source: str) -> bool:
        _arity("fs.is_file", args, 1, span, source)
        return os.path.isfile(_str("fs.is_file", args[0], span, source))

    def is_dir(args: List[Any], span: SourceSpan, source: str) -> bool:
        _arity("fs.is_dir", args, 1, span, source)
        return os.path.isdir(_str("fs.is_dir", args[0], span, source))

    def list_dir(args: List[Any], span: SourceSpan, source: str) -> List[str]:
        _arity_range("fs.list_dir", args, 0, 1, span, source)
        path = _str("fs.list_dir", args[0], span, source) if args else "."
        try:
            return sorted(os.listdir(path))
        except OSError as exc:
            raise RivetRuntimeError(f"Cannot list {path!r}: {exc}", span=span, source=source)

    def mkdir(args: List[Any], span: SourceSpan, source: str) -> None:
        _arity("fs.mkdir", args, 1, span, source)
        try:
            os.makedirs(_str("fs.mkdir", args[0], span, source), exist_ok=True)
        except OSError as exc:
            raise RivetRuntimeError(f"Cannot create directory: {exc}", span=span, source=source)
        return None

    def remove(args: List[Any], span: SourceSpan, source: str) -> None:
        _arity("fs.remove", args, 1, span, source)
        path = _str("fs.remove", args[0], span, source)
        try:
            os.remove(path)
        except OSError as exc:
            raise RivetRuntimeError(f"Cannot remove {path!r}: {exc}", span=span, source=source)
        return None

    def join_path(args: List[Any], span: SourceSpan, source: str) -> str:
        if not args:
            raise RivetRuntimeError("`fs.join()` expects at least 1 argument", span=span, source=source)
        return os.path.join(*(_str("fs.join", a, span, source) for a in args))

    def dirname(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity("fs.dirname", args, 1, span, source)
        return os.path.dirname(_str("fs.dirname", args[0], span, source))

    def basename(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity("fs.basename", args, 1, span, source)
        return os.path.basename(_str("fs.basename", args[0], span, source))

    def ext(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity("fs.ext", args, 1, span, source)
        return os.path.splitext(_str("fs.ext", args[0], span, source))[1]

    return RivetModule(
        name="fs",
        exports={
            "read": _fn("fs.read", read),
            "write": _fn("fs.write", write),
            "append": _fn("fs.append", append),
            "exists": _fn("fs.exists", exists),
            "is_file": _fn("fs.is_file", is_file),
            "is_dir": _fn("fs.is_dir", is_dir),
            "list_dir": _fn("fs.list_dir", list_dir),
            "mkdir": _fn("fs.mkdir", mkdir),
            "remove": _fn("fs.remove", remove),
            "join": _fn("fs.join", join_path),
            "dirname": _fn("fs.dirname", dirname),
            "basename": _fn("fs.basename", basename),
            "ext": _fn("fs.ext", ext),
        },
    )


def _build_json() -> RivetModule:
    def parse(args: List[Any], span: SourceSpan, source: str) -> Any:
        _arity("json.parse", args, 1, span, source)
        text = _str("json.parse", args[0], span, source)
        try:
            return _from_python(_json.loads(text))
        except _json.JSONDecodeError as exc:
            raise RivetRuntimeError(f"Invalid JSON: {exc}", span=span, source=source)

    def stringify(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity_range("json.stringify", args, 1, 2, span, source)
        obj = _to_python(args[0], span, source)
        indent = _int("json.stringify", args[1], span, source) if len(args) == 2 else None
        return _json.dumps(obj, indent=indent)

    return RivetModule(
        name="json",
        exports={
            "parse": _fn("json.parse", parse),
            "stringify": _fn("json.stringify", stringify),
        },
    )


def _build_time() -> RivetModule:
    def now(args: List[Any], span: SourceSpan, source: str) -> float:
        _arity("time.now", args, 0, span, source)
        return _time.time()

    def sleep(args: List[Any], span: SourceSpan, source: str) -> None:
        _arity("time.sleep", args, 1, span, source)
        sec = _num("time.sleep", args[0], span, source)
        if sec < 0:
            raise RivetRuntimeError("`time.sleep()` duration cannot be negative", span=span, source=source)
        _time.sleep(sec)
        return None

    def fmt(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity_range("time.format", args, 0, 2, span, source)
        pattern = _str("time.format", args[0], span, source) if args else "%Y-%m-%d %H:%M:%S"
        ts = _num("time.format", args[1], span, source) if len(args) == 2 else _time.time()
        return datetime.datetime.fromtimestamp(ts).strftime(pattern)

    return RivetModule(
        name="time",
        exports={
            "now": _fn("time.now", now),
            "sleep": _fn("time.sleep", sleep),
            "format": _fn("time.format", fmt),
            "year": _fn("time.year", lambda a, s, r: datetime.datetime.now().year),
            "month": _fn("time.month", lambda a, s, r: datetime.datetime.now().month),
            "day": _fn("time.day", lambda a, s, r: datetime.datetime.now().day),
        },
    )


def _build_random() -> RivetModule:
    def r_int(args: List[Any], span: SourceSpan, source: str) -> int:
        _arity("random.int", args, 2, span, source)
        lo = _int("random.int", args[0], span, source)
        hi = _int("random.int", args[1], span, source)
        if lo > hi:
            raise RivetRuntimeError("`random.int()` min cannot exceed max", span=span, source=source)
        return _random.randint(lo, hi)

    def r_float(args: List[Any], span: SourceSpan, source: str) -> float:
        _arity_range("random.float", args, 0, 2, span, source)
        if not args:
            return _random.random()
        if len(args) == 2:
            return _random.uniform(_num("random.float", args[0], span, source), _num("random.float", args[1], span, source))
        raise RivetRuntimeError("`random.float()` expects 0 or 2 arguments", span=span, source=source)

    def choice(args: List[Any], span: SourceSpan, source: str) -> Any:
        _arity("random.choice", args, 1, span, source)
        if not isinstance(args[0], (list, str)) or not args[0]:
            raise RivetRuntimeError("`random.choice()` expects a non-empty list or string", span=span, source=source)
        return _random.choice(args[0])

    def shuffle(args: List[Any], span: SourceSpan, source: str) -> List[Any]:
        _arity("random.shuffle", args, 1, span, source)
        if not isinstance(args[0], list):
            raise RivetRuntimeError("`random.shuffle()` expects a list", span=span, source=source)
        _random.shuffle(args[0])
        return args[0]

    def seed(args: List[Any], span: SourceSpan, source: str) -> None:
        _arity("random.seed", args, 1, span, source)
        _random.seed(args[0])
        return None

    return RivetModule(
        name="random",
        exports={
            "int": _fn("random.int", r_int),
            "float": _fn("random.float", r_float),
            "choice": _fn("random.choice", choice),
            "shuffle": _fn("random.shuffle", shuffle),
            "seed": _fn("random.seed", seed),
        },
    )


def _build_sys() -> RivetModule:
    def env(args: List[Any], span: SourceSpan, source: str) -> Any:
        _arity_range("sys.env", args, 1, 2, span, source)
        key = _str("sys.env", args[0], span, source)
        default = args[1] if len(args) == 2 else None
        return os.environ.get(key, default)

    def exit_fn(args: List[Any], span: SourceSpan, source: str) -> None:
        _arity_range("sys.exit", args, 0, 1, span, source)
        code = _int("sys.exit", args[0], span, source) if args else 0
        raise SystemExit(code)

    def cwd(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity("sys.cwd", args, 0, span, source)
        return os.getcwd()

    from . import __version__

    return RivetModule(
        name="sys",
        exports={
            "args": list(_sys.argv[1:]),
            "platform": _sys.platform,
            "version": __version__,
            "env": _fn("sys.env", env),
            "exit": _fn("sys.exit", exit_fn),
            "cwd": _fn("sys.cwd", cwd),
        },
    )


def _build_re() -> RivetModule:
    def match(args: List[Any], span: SourceSpan, source: str) -> bool:
        _arity("re.match", args, 2, span, source)
        pat = _str("re.match", args[0], span, source)
        text = _str("re.match", args[1], span, source)
        try:
            return _re.match(pat, text) is not None
        except _re.error as exc:
            raise RivetRuntimeError(f"Invalid regex {pat!r}: {exc}", span=span, source=source)

    def search(args: List[Any], span: SourceSpan, source: str) -> Any:
        _arity("re.search", args, 2, span, source)
        pat = _str("re.search", args[0], span, source)
        text = _str("re.search", args[1], span, source)
        try:
            m = _re.search(pat, text)
            return m.group(0) if m else None
        except _re.error as exc:
            raise RivetRuntimeError(f"Invalid regex {pat!r}: {exc}", span=span, source=source)

    def find_all(args: List[Any], span: SourceSpan, source: str) -> List[Any]:
        _arity("re.find_all", args, 2, span, source)
        pat = _str("re.find_all", args[0], span, source)
        text = _str("re.find_all", args[1], span, source)
        try:
            return [x if isinstance(x, str) else list(x) for x in _re.findall(pat, text)]
        except _re.error as exc:
            raise RivetRuntimeError(f"Invalid regex {pat!r}: {exc}", span=span, source=source)

    def replace(args: List[Any], span: SourceSpan, source: str) -> str:
        _arity("re.replace", args, 3, span, source)
        pat = _str("re.replace", args[0], span, source)
        repl = _str("re.replace", args[1], span, source)
        text = _str("re.replace", args[2], span, source)
        try:
            return _re.sub(pat, repl, text)
        except _re.error as exc:
            raise RivetRuntimeError(f"Invalid regex {pat!r}: {exc}", span=span, source=source)

    def split(args: List[Any], span: SourceSpan, source: str) -> List[str]:
        _arity("re.split", args, 2, span, source)
        pat = _str("re.split", args[0], span, source)
        text = _str("re.split", args[1], span, source)
        try:
            return _re.split(pat, text)
        except _re.error as exc:
            raise RivetRuntimeError(f"Invalid regex {pat!r}: {exc}", span=span, source=source)

    return RivetModule(
        name="re",
        exports={
            "match": _fn("re.match", match),
            "search": _fn("re.search", search),
            "find_all": _fn("re.find_all", find_all),
            "replace": _fn("re.replace", replace),
            "split": _fn("re.split", split),
        },
    )


def _build_http() -> RivetModule:
    def get(args: List[Any], span: SourceSpan, source: str) -> RivetMap:
        _arity("http.get", args, 1, span, source)
        url = _str("http.get", args[0], span, source)
        try:
            with urllib.request.urlopen(url, timeout=15) as resp:
                m = RivetMap()
                m.set("status", resp.status)
                m.set("body", resp.read().decode("utf-8", errors="replace"))
                return m
        except (urllib.error.URLError, OSError) as exc:
            raise RivetRuntimeError(f"HTTP GET failed for {url!r}: {exc}", span=span, source=source)

    def post(args: List[Any], span: SourceSpan, source: str) -> RivetMap:
        _arity_range("http.post", args, 2, 3, span, source)
        url = _str("http.post", args[0], span, source)
        data = format_value(args[1]).encode("utf-8")
        headers: Dict[str, str] = {}
        if len(args) == 3 and isinstance(args[2], RivetMap):
            for k, v in args[2].items():
                headers[format_value(k)] = format_value(v)
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                m = RivetMap()
                m.set("status", resp.status)
                m.set("body", resp.read().decode("utf-8", errors="replace"))
                return m
        except (urllib.error.URLError, OSError) as exc:
            raise RivetRuntimeError(f"HTTP POST failed for {url!r}: {exc}", span=span, source=source)

    return RivetModule(
        name="http",
        exports={
            "get": _fn("http.get", get),
            "post": _fn("http.post", post),
        },
    )


_STDLIB_FACTORIES: Dict[str, Callable[[], RivetModule]] = {
    "math": _build_math,
    "fs": _build_fs,
    "json": _build_json,
    "time": _build_time,
    "random": _build_random,
    "sys": _build_sys,
    "re": _build_re,
    "http": _build_http,
}


def get_stdlib_names() -> List[str]:
    return sorted(_STDLIB_FACTORIES.keys())


def load_stdlib_module(name: str) -> RivetModule | None:
    factory = _STDLIB_FACTORIES.get(name)
    if factory is None:
        return None
    return factory()
