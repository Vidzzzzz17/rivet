"""Deterministic native source generator and independent Python oracle.

No compiler/interpreter internals are imported here. The generators are bounded
and use host arbitrary-precision integers and lists as the reference model.
"""
from dataclasses import dataclass
import argparse
import hashlib
import json

SEEDS = (17, 0xA11CE, 0xC0FFEE, 20270101)
WIDTHS = {
    "i64": (-(1 << 63), (1 << 63) - 1),
    "i32": (-(1 << 31), (1 << 31) - 1),
    "i16": (-(1 << 15), (1 << 15) - 1),
    "u32": (0, (1 << 32) - 1),
    "u16": (0, (1 << 16) - 1),
    "u8": (0, 255),
}
OPS = ("+", "-", "*", "%", "idiv")
PRELUDE = """fn alter(a:&mut i64,b:&mut i64,d:i64):i64
    a+=d
    b-=d
    return a+b
end
fn inspect(a:&i64,b:&i64):i64=a-b
fn next_index(counter:&mut i64):i64
    let before=counter
    counter+=1
    return before
end
fn combine_order(a:i64,b:i64):i64=a*100+b
fn produce(n:i64,base:i64):Vec[i64]
    let data:Vec[i64]=vec()
    for item in 0..n
        push(&mut data,base+item)
    end
    return move(data)
end
fn consume_owned(data:Vec[i64]):i64
    return sum_range(&data,0,len(data))
end
"""
MAX_VECTOR = 10


class PRNG:
    """Portable unsigned 64-bit LCG; identical across supported Python versions."""
    def __init__(self, seed):
        self.state = seed & ((1 << 64) - 1)

    def below(self, limit):
        if limit <= 0:
            raise ValueError("positive bound needed")
        self.state = (6364136223846793005 * self.state + 1442695040888963407) & ((1 << 64) - 1)
        return (self.state >> 32) % limit

    def choose(self, items):
        return items[self.below(len(items))]

    def integer(self, lo, hi):
        return lo + self.below(hi - lo + 1)


@dataclass(frozen=True)
class Case:
    identity: str
    body: str
    expected: tuple = ()
    error: str = ""
    rejected: bool = False

    def source(self):
        return PRELUDE + wrap(self.body)


class RefTrap(Exception):
    pass


def checked(value, typ):
    lower, upper = WIDTHS[typ]
    if not lower <= value <= upper:
        raise RefTrap("overflow")
    return value


def calculate(a, op, b, typ):
    """Independent checked integer oracle: no fixed-width host overflow."""
    if op == "+":
        result = a + b
    elif op == "-":
        result = a - b
    elif op == "*":
        result = a * b
    elif op == "%":
        if b == 0:
            raise RefTrap("modulo by zero")
        result = a % b  # specified floor remainder, even for negative divisors
    elif op == "idiv":
        if b == 0:
            raise RefTrap("division by zero")
        # No float conversion: division truncates toward zero for every i64.
        magnitude = abs(a) // abs(b)
        result = -magnitude if (a < 0) != (b < 0) else magnitude
    else:
        raise ValueError(op)
    return checked(result, typ)


def typed(value, typ):
    return str(value) if typ == "i64" else f"{typ}({value})"


def operation(a, op, b):
    return f"idiv({a},{b})" if op == "idiv" else f"({a} {op} {b})"


def wrap(body):
    return "if true\n" + "".join("    " + line + "\n" for line in body.splitlines()) + "end\n"


def arithmetic(seed, rng):
    cases = []
    for i in range(30):
        typ = tuple(WIDTHS)[i % len(WIDTHS)]
        lo, hi = WIDTHS[typ]
        edges = [lo, lo + 1, hi - 1, hi, 0, 1, min(hi, 2), min(hi, 31)]
        if lo < 0:
            edges += [-1, -2, -31]
        # Select both extreme and small values; retry independently checked
        # combinations to ensure the success corpus has valid intermediates.
        for retry in range(80):
            a, b, c = (rng.choose(edges) if rng.below(3) else rng.integer(max(lo, -99), min(hi, 99))
                       for _ in range(3))
            first = OPS[i % len(OPS)] if retry == 0 else rng.choose(OPS)
            second = rng.choose(OPS)
            try:
                midpoint = calculate(a, first, b, typ)
                expect = calculate(midpoint, second, c, typ)
                break
            except RefTrap:
                continue
        else:
            raise AssertionError("bounded generator exhausted integer candidates")
        body = (
            f"let a={typed(a, typ)}\nlet b={typed(b, typ)}\nlet c={typed(c, typ)}\n"
            f"let mid={operation('a', first, 'b')}\n"
            f"say i64(mid)\nsay i64({operation('mid', second, 'c')})\n"
        )
        cases.append(Case(f"{seed}-arith-{i:02}", body, (midpoint, expect)))
    return cases


def control(seed, rng):
    cases = []
    for i in range(12):
        start = rng.integer(-9, 7)
        stop = start + rng.integer(0, 18)
        cut = rng.integer(start, stop + 2)
        divisor = rng.integer(2, 5)
        scale = rng.integer(-5, 5)
        offset = rng.integer(-12, 12)
        result, visits, observed_stop = offset, 0, stop
        for number in range(start, stop):
            observed_stop = -99
            if number == cut:
                break
            if number % divisor == 0:
                continue
            result += number * scale + offset
            visits += 1
        body = f"""let finish={stop}
let total={offset}
let visits=0
for number in {start}..finish
    finish=-99
    if number=={cut}
        break
    end
    if number%{divisor}==0
        continue
    end
    total+=number*({scale})+({offset})
    number+=100
    visits+=1
end
say total
say visits
say finish
"""
        # Random short-circuit cases include an actual unreachable trap.
        body += "say false and (idiv(1,0)==0)\nsay true or (idiv(1,0)==0)\n"
        cases.append(Case(f"{seed}-control-{i:02}", body,
                          (result, visits, observed_stop, "false", "true")))
    return cases


def vectors(seed, rng):
    cases = []
    for i in range(8):
        current = "v"
        values = []
        statements = ["let v:Vec[i64]=vec()"]
        output = []
        for step in range(14):
            op = rng.choose(("push", "push", "pop", "fill", "copy", "view", "set", "clear", "reserve"))
            if not values and op in {"pop", "view", "set"}:
                op = "push"
            if op == "push" and len(values) == MAX_VECTOR:
                op = "pop"
            if op == "push":
                n = rng.integer(-80, 80)
                statements.append(f"push(&mut {current},{n})")
                values.append(n)
            elif op == "pop":
                statements.append(f"say pop(&mut {current})")
                output.append(values.pop())
            elif op == "fill":
                low = rng.integer(0, len(values))
                high = rng.integer(low, len(values))
                n = rng.integer(-80, 80)
                statements.append(f"say fill_range(&mut {current},{low},{high},{n})")
                output.append(high - low)
                values[low:high] = [n] * (high - low)
            elif op == "copy":
                low = rng.integer(0, len(values))
                high = rng.integer(low, len(values))
                size = high - low
                where = rng.integer(0, len(values) - size)
                statements.append(f"say copy_within(&mut {current},{where},{low},{high})")
                output.append(size)
                # Slice copy creates an independent snapshot, including
                # overlapping source/destination intervals.
                values[where:where + size] = values[low:high]
            elif op == "view":
                low = rng.integer(0, len(values) - 1)
                high = rng.integer(low + 1, len(values))
                at = rng.integer(0, high - low - 1)
                delta = rng.integer(-10, 10)
                statements += ["if true", f"    let sub=view(&mut {current},{low},{high})",
                               f"    sub[{at}]+={delta}", "end"]
                values[low + at] += delta
            elif op == "set":
                at = rng.integer(0, len(values) - 1)
                n = rng.integer(-80, 80)
                statements.append(f"{current}[{at}]={n}")
                values[at] = n
            elif op == "clear":
                statements.append(f"clear(&mut {current})")
                values.clear()
            elif op == "reserve":
                reserve = rng.integer(0, MAX_VECTOR * 2)
                statements.append(f"say reserve(&mut {current},{reserve})>={reserve}")
                output.append("true")
            if step == 6:
                # Transfer one owner and continue modeling through the new name.
                statements.append(f"let moved=move({current})")
                current = "moved"
            statements += [f"say len({current})", f"say sum_range(&{current},0,len({current}))"]
            output += [len(values), sum(values)]
            # Exact observational state after each mutation; not just a checksum.
            for at, n in enumerate(values):
                statements.append(f"say {current}[{at}]")
                output.append(n)
        cases.append(Case(f"{seed}-vector-{i:02}", "\n".join(statements) + "\n", tuple(output)))
    return cases


def ownership(seed, rng):
    cases = []
    for i in range(8):
        n = rng.integer(2, 6)
        values = [rng.integer(-80, 80) for _ in range(n)]
        first = rng.integer(0, n - 1)
        second = rng.choose([j for j in range(n) if j != first])
        delta = rng.integer(-30, 30)
        original = list(values)
        values[first] += delta
        values[second] -= delta
        body = (f"let arr=[{','.join(map(str, original))}]\nlet copied=arr\n"
                f"say alter(&mut arr[{first}],&mut arr[{second}],{delta})\n")
        expected = [values[first] + values[second]]
        for j in range(n):
            body += f"say arr[{j}]\nsay copied[{j}]\n"
            expected += [values[j], original[j]]
        # Read-only aliasing is allowed, even when both references overlap.
        body += f"say inspect(&arr[{first}],&arr[{first}])\n"
        expected.append(0)
        cases.append(Case(f"{seed}-ownership-{i:02}", body, tuple(expected)))
        invalid = (
            (f"let arr=[{','.join(map(str, original))}]\n"
             f"say alter(&mut arr[{first}],&mut arr[{first}],{delta})\n", "Conflicting loans"),
            (f"let arr=[{','.join(map(str, original))}]\nlet idx={first}\n"
             f"say alter(&mut arr[idx],&mut arr[{second}],{delta})\n", "Conflicting loans"),
        )
        for k, (rejected, reason) in enumerate(invalid):
            cases.append(Case(f"{seed}-alias-{i:02}-{k}", rejected, error=reason, rejected=True))
        # Observe violation after a valid move; values/lengths determined by
        # independent generator rather than a single hardcoded example.
        body = (f"let v=buffer({n})\nlet other=move(v)\nsay len(other)\nsay len(v)\n")
        cases.append(Case(f"{seed}-move-{i:02}", body, error="moved", rejected=True))
    return cases


def effects(seed, rng):
    cases = []
    for i in range(4):
        base = rng.integer(0, 15)
        n = rng.integer(2, 6)
        original = [rng.integer(-50, 50) for _ in range(n)]
        at = rng.integer(0, n - 1)
        values = list(original)
        # The first side effect selects the array slot, then the RHS uses
        # the incremented counter. Computing the index twice changes output.
        values[at] += at + 1
        flag = rng.choose(("true", "false"))
        short_counter = base + (1 if flag == "true" else 0)
        body = f"""let count={base}
say combine_order(next_index(&mut count),next_index(&mut count))
say count
let arr=[{','.join(map(str, original))}]
let idx={at}
arr[next_index(&mut idx)]+=next_index(&mut idx)
say idx
"""
        expected = [base * 100 + base + 1, base + 2, at + 2]
        for j, value in enumerate(values):
            body += f"say arr[{j}]\n"
            expected.append(value)
        body += f"""let short_count={base}
say {flag} and (next_index(&mut short_count)>=0)
say short_count
let owned=produce({n},{base})
say consume_owned(move(owned))
"""
        expected += [flag, short_counter, sum(range(base, base + n))]
        cases.append(Case(f"{seed}-effects-{i:02}", body, tuple(expected)))
    # Rejection is also from a live lexical loan, not only call-argument alias.
    n = rng.integer(1, 8)
    low = rng.integer(0, n - 1)
    high = rng.integer(low + 1, n)
    cases.extend([
        Case(f"{seed}-view-write", f"let v=buffer({n})\nlet s=view(&v,{low},{high})\nv[{low}]=u8(1)\n",
             error="during an active loan", rejected=True),
        Case(f"{seed}-view-move", f"let v=buffer({n})\nlet s=view(&mut v,{low},{high})\nlet b=move(v)\n",
             error="during an active loan", rejected=True),
        Case(f"{seed}-view-resize", f"let v=buffer({n})\nlet s=view(&v,{low},{high})\nresize(&mut v,{n+1})\n",
             error="Conflicting loans", rejected=True),
    ])
    return cases


def traps(seed, rng):
    cases = []
    for i, (typ, (lower, upper)) in enumerate(WIDTHS.items()):
        magnitude = rng.integer(1, min(upper, 8))
        a, op, b = upper, "+", magnitude
        try:
            calculate(a, op, b, typ)
        except RefTrap as error:
            reason = str(error)
        else:
            raise AssertionError("generator expected overflow")
        body = f"let a={typed(a, typ)}\nlet b={typed(b, typ)}\nsay {operation('a', op, 'b')}\n"
        cases.append(Case(f"{seed}-trap-overflow-{i:02}", body, error=reason))
        # A second checked-failure mode varies by seed and type.
        a, op, b = (lower, "-", magnitude) if rng.below(2) else (upper, "idiv", 0)
        try:
            calculate(a, op, b, typ)
        except RefTrap as error:
            reason = str(error)
        else:
            raise AssertionError("generator expected trap")
        body = f"let a={typed(a, typ)}\nlet b={typed(b, typ)}\nsay {operation('a', op, 'b')}\n"
        cases.append(Case(f"{seed}-trap-boundary-{i:02}", body, error=reason))
    n = rng.integer(1, 8)
    bad = rng.choose((-1, n, n + 1))
    cases += [
        Case(f"{seed}-trap-index", f"let v=buffer({n})\nlet at={bad}\nsay v[at]\n", error="out of bounds"),
        Case(f"{seed}-trap-slice", f"let v=buffer({n})\nlet s=view(&v,0,{n+1})\nsay len(s)\n", error="slice range out of bounds"),
        Case(f"{seed}-trap-pop", "let v:Vec[i64]=vec()\nsay pop(&mut v)\n", error="pop from empty vector"),
        Case(f"{seed}-trap-intermediate-sum",
             f"let v:Vec[i64]=vec()\npush(&mut v,{WIDTHS['i64'][1]})\npush(&mut v,{n})\npush(&mut v,-{n})\nsay sum_range(&v,0,3)\n",
             error="integer overflow"),
        Case(f"{seed}-trap-modulo", f"let n={n}\nlet zero=0\nsay n%zero\n", error="modulo by zero"),
    ]
    return cases


def corpus():
    cases = []
    for seed in SEEDS:
        rng = PRNG(seed)
        for generator in (arithmetic, control, vectors, ownership, effects, traps):
            cases.extend(generator(seed, rng))
    return cases


def digest(cases):
    data = (PRELUDE, [(c.identity, c.body, c.expected, c.error, c.rejected) for c in cases])
    return hashlib.sha256(json.dumps(data, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def expected_line(value):
    return str(value).encode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--list", action="store_true")
    action.add_argument("--case", help="Print one exact, standalone .rvt source")
    action.add_argument("--fingerprint", action="store_true")
    action.add_argument("--expected", help="Print reference outcome for one case")
    args = parser.parse_args()
    all_cases = corpus()
    if args.fingerprint:
        print(digest(all_cases))
        return
    if args.list:
        for case in all_cases:
            print(case.identity, "reject" if case.rejected else "trap" if case.error else "success")
        return
    identity = args.case or args.expected
    case = next((c for c in all_cases if c.identity == identity), None)
    if case is None:
        parser.error("unknown case ID; use --list")
    if args.case:
        print(case.source(), end="")
    else:
        print(json.dumps({"expected": case.expected, "error": case.error, "rejected": case.rejected}))


if __name__ == "__main__":
    main()
