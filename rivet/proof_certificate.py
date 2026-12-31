"""Machine-checkable certificates for a deliberately small checked-i64 IR.

The checker is independent of Rivet's runtime, parser, and native C emitter.
It verifies affine arithmetic over an explicit box of input assumptions;
it does not certify source translation, generated C, or machine code.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

MIN_I64 = -(1 << 63)
MAX_I64 = (1 << 63) - 1
MAX_BYTES = 256 * 1024
MAX_INPUTS = 32
MAX_STEPS = 128
MAX_POSTS = 64
IR_SCHEMA = "rivet-affine-i64-v1"
CERT_SCHEMA = "rivet-affine-certificate-v1"
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z")


class ProofError(ValueError):
    """Malformed, unsupported, unproven or inconsistent proof obligation."""


def _fail(message):
    raise ProofError(message)


def _keys(obj, keys, label):
    if type(obj) is not dict or set(obj) != set(keys):
        _fail(f"{label}: expected exactly {', '.join(keys)}")


def _i64(value, label):
    if type(value) is not int or not MIN_I64 <= value <= MAX_I64:
        _fail(f"{label}: expected signed i64")
    return value


def _name(value, label):
    if type(value) is not str or not _NAME.fullmatch(value) or value == "result":
        _fail(f"{label}: invalid or reserved identifier")
    return value


def _list(value, limit, label):
    if type(value) is not list or len(value) > limit:
        _fail(f"{label}: expected list of at most {limit} entries")
    return value


def _canonical(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True, allow_nan=False).encode("ascii")
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise ProofError("invalid JSON value") from exc


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _fail(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _parse_int(token):
    # Valid operands fit i64; proof-only differences fit unsigned 64-bit.
    # Keep integer conversions bounded even on Python versions without limits.
    if len(token) > 21:
        _fail("integer token too large")
    return int(token)


def _read_json(path):
    try:
        if path == "-":
            raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        else:
            with Path(path).open("rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            _fail(f"{path}: proof input exceeds {MAX_BYTES} bytes")
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                          parse_int=_parse_int,
                          parse_float=lambda token: _fail("floating point not supported"),
                          parse_constant=lambda token: _fail(f"invalid number {token}"))
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, ProofError):
            raise
        raise ProofError(f"invalid JSON input {path!r}: {exc}") from exc


# An affine expression is the pair (constant, coefficient tuple) in Z.
# All bounds are mathematical integers, never wrapped machine arithmetic.
def _constant(value, count):
    return (value, (0,) * count)


def _combine(left, right, sign):
    return (left[0] + sign * right[0],
            tuple(a + sign * b for a, b in zip(left[1], right[1])))


def _scale(form, factor):
    return form[0] * factor, tuple(value * factor for value in form[1])


def _bounds(form, domain):
    lo = hi = form[0]
    for coefficient, (minimum, maximum) in zip(form[1], domain):
        if coefficient >= 0:
            lo += coefficient * minimum
            hi += coefficient * maximum
        else:
            lo += coefficient * maximum
            hi += coefficient * minimum
    return lo, hi


def _operand(value, env, count):
    if type(value) is int:
        return _constant(_i64(value, "literal"), count)
    if type(value) is str and value in env:
        return env[value]
    _fail("operand: expected an i64 literal or a previously defined value")


def _claim(form, domain):
    lower, upper = _bounds(form, domain)
    return {"lower": lower, "upper": upper}


def _checked_claim(form, domain, label):
    claim = _claim(form, domain)
    if claim["lower"] < MIN_I64 or claim["upper"] > MAX_I64:
        _fail(f"{label}: i64 overflow possible; obligation not proved")
    return claim


def _prove_comparison(op, claim):
    lower, upper = claim["lower"], claim["upper"]
    if op == "eq":
        return lower == upper == 0
    if op == "ne":
        return upper < 0 or lower > 0
    if op == "lt":
        return upper < 0
    if op == "le":
        return upper <= 0
    if op == "gt":
        return lower > 0
    if op == "ge":
        return lower >= 0
    _fail("postcondition: unsupported comparison")


def _derive(program):
    _keys(program, ("schema", "inputs", "steps", "return", "ensures"), "program")
    if program["schema"] != IR_SCHEMA:
        _fail("unsupported IR schema")
    inputs = program["inputs"]
    if type(inputs) is not dict or len(inputs) > MAX_INPUTS:
        _fail(f"inputs: expected object with at most {MAX_INPUTS} entries")
    for name in inputs:
        _name(name, "input")
    names = sorted(inputs)
    count = len(names)
    env = {}
    domain = []
    for index, name in enumerate(names):
        bounds = inputs[name]
        if type(bounds) is not list or len(bounds) != 2:
            _fail(f"input {name}: expected [minimum, maximum]")
        lo, hi = (_i64(x, f"input {name}") for x in bounds)
        if lo > hi:
            _fail(f"input {name}: reversed interval")
        domain.append((lo, hi))
        env[name] = (0, tuple(int(i == index) for i in range(count)))

    steps = []
    for step in _list(program["steps"], MAX_STEPS, "steps"):
        _keys(step, ("name", "op", "left", "right"), "step")
        name = _name(step["name"], "step")
        if name in env:
            _fail(f"step {name}: duplicate definition")
        left = _operand(step["left"], env, count)
        right = _operand(step["right"], env, count)
        op = step["op"]
        if op == "add":
            form = _combine(left, right, 1)
        elif op == "sub":
            form = _combine(left, right, -1)
        elif op == "mul":
            # Literal-only multiplication keeps the expressions affine.
            if type(step["left"]) is int:
                form = _scale(right, step["left"])
            elif type(step["right"]) is int:
                form = _scale(left, step["right"])
            else:
                _fail(f"step {name}: multiplication requires a literal factor")
        else:
            _fail(f"step {name}: unsupported arithmetic operation")
        steps.append({"name": name, **_checked_claim(form, domain, f"step {name}")})
        env[name] = form

    returned = _operand(program["return"], env, count)
    env["result"] = returned
    result = _checked_claim(returned, domain, "return")
    posts = _list(program["ensures"], MAX_POSTS, "ensures")
    if not posts:
        _fail("ensures: at least one explicit postcondition required")
    obligations = []
    for index, post in enumerate(posts):
        _keys(post, ("op", "left", "right"), "postcondition")
        left = _operand(post["left"], env, count)
        right = _operand(post["right"], env, count)
        # Mathematical difference is proof-only. A machine comparison does
        # not subtract its operands, so this bound need not fit signed i64.
        difference = _claim(_combine(left, right, -1), domain)
        op = post["op"]
        if not _prove_comparison(op, difference):
            _fail(f"postcondition {index}: not proved over the input domain")
        obligations.append({"index": index, "op": op, **difference})
    return steps, result, obligations


def prove(program):
    """Produce a deterministic certificate, or reject an unproved obligation."""
    steps, returned, obligations = _derive(program)
    return {
        "schema": CERT_SCHEMA,
        "program_sha256": hashlib.sha256(_canonical(program)).hexdigest(),
        "steps": steps,
        "return": returned,
        "ensures": obligations,
    }


def check(program, certificate):
    """Verify every claim from the explicit IR, independently of the producer.

    On success returns True. Non-canonical data types, altered fields, failed
    obligations, and digest mismatch raise ProofError.
    """
    # Use canonical JSON comparison rather than Python equality: in Python
    # True == 1, which would otherwise admit a malformed certificate.
    if type(certificate) is not dict:
        _fail("certificate: expected object")
    expected = prove(program)
    if _canonical(certificate) != _canonical(expected):
        _fail("certificate mismatch (program digest, schema or proof claims)")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    producer = sub.add_parser("prove", help="write checked certificate JSON to stdout")
    producer.add_argument("program", help="IR JSON file, or - for stdin")
    verifier = sub.add_parser("check", help="verify certificate against IR")
    verifier.add_argument("program", help="IR JSON file, or - for stdin")
    verifier.add_argument("certificate", help="certificate JSON file, or - for stdin")
    args = parser.parse_args(argv)
    try:
        if args.command == "check" and args.program == args.certificate == "-":
            _fail("only one input can be stdin")
        program = _read_json(args.program)
        if args.command == "prove":
            sys.stdout.write(json.dumps(prove(program), sort_keys=True, indent=2) + "\n")
        else:
            check(program, _read_json(args.certificate))
            print("Verified: affine i64 overflow and postcondition obligations")
        return 0
    except ProofError as exc:
        print(f"Proof rejected: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
