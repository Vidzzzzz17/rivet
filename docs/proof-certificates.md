# Checked affine proof certificates (experimental)

Rivet now includes a standalone machine checker for a **small, explicit checked-i64
intermediate representation**. It is independent of the source parser, compiler,
native C emitter and runtime. It is a first verification milestone, not a proof
of the existing compiler or executable. No native runtime checks are removed.

## What is proved

Given the stated closed integer interval for every input, the checker proves
that for **every** combination of inputs inside those intervals:

- Each intermediate addition, subtraction and literal multiplication fits
  signed i64 (including operations whose values are later unused).
- The return value fits signed i64.
- Every declared postcondition holds by a symbolic affine argument.

An affine expression has a constant and one integer coefficient per input.
The checker derives those forms exactly, using mathematical integers, and
computes extrema over the input box by choosing each endpoint according to
the coefficient sign. This preserves correlations: for example, `(x+y)-y`
retains exactly the same affine form as `x`. It does not enumerate a sample
of inputs. Postcondition comparison bounds use an exact mathematical difference,
not a potentially overflowing machine subtraction. For inequality `ne`,
the checker only accepts a difference interval that excludes zero. It may
conservatively reject true contracts requiring more expressive reasoning.

The certificate records each intermediate interval, return interval and the
difference interval for each postcondition, plus the SHA-256 of the canonical
IR JSON. Verification re-derives every claim from the separately supplied IR
and rejects any mismatch. The verifier does not trust reported bounds or
checks from a compiler. The checker and Python integer arithmetic constitute
the trusted computing base; the checker itself has not been formally proved.

## Example

The following **manual IR** corresponds to the simple intent of this Rivet
function, with input assumptions `0 <= i <= 31`. Translation equivalence
between Rivet and this IR is **not** currently verified.

```rivet
fn slot(i: i64): i64
    requires i >= 0 and i <= 31
    ensures result >= 1 and result <= 63
    return i * 2 + 1
end
```

Save the explicit IR as `slot.json`:

```json
{
  "schema": "rivet-affine-i64-v1",
  "inputs": {"i": [0, 31]},
  "steps": [
    {"name": "twice", "op": "mul", "left": "i", "right": 2},
    {"name": "index", "op": "add", "left": "twice", "right": 1}
  ],
  "return": "index",
  "ensures": [
    {"op": "ge", "left": "result", "right": 1},
    {"op": "le", "left": "result", "right": 63}
  ]
}
```

Run from the repository root, with Python 3.9+:

```sh
python -m rivet.proof_certificate prove slot.json > slot-proof.json
python -m rivet.proof_certificate check slot.json slot-proof.json
```

The certificate reports `twice` in [0, 62], `index` and return in [1, 63],
and postcondition difference intervals [0, 62] and [-62, 0].
The checker prints:

```
Verified: affine i64 overflow and postcondition obligations
```

Changing the input range, digest, any proof interval or postcondition will
invalidate the certificate. If the changed program itself has an unproved
obligation, the checker rejects it before comparison. Invalid proofs return
exit status 1 and a diagnostic on stderr. `prove` writes JSON only to stdout;
`-` accepts one input through stdin.

## IR constraints

- The schema and all fields must match the exact documented JSON shape.
- Inputs: at most 32 named i64 variables with nonempty closed intervals.
  Names are ASCII identifiers up to 64 characters; `result` is reserved.
- Steps: at most 128 single-assignment named operations, strictly source-order,
  with two operands that are earlier values or signed i64 literals.
  Operations are `add`, `sub`, and `mul` with at least one literal operand.
- The return is an earlier value or i64 literal.
- One to 64 postconditions compare earlier values, `result`, or i64 literals
  with `eq`, `ne`, `lt`, `le`, `gt`, or `ge`.
- Input JSON is limited to 256 KiB for each file; duplicate keys, floats,
  nonfinite values, oversized integers, booleans where integers are needed,
  unknown fields and unsupported IR operations are rejected.

No loops, branches, function calls, arbitrary multiplication, pointers,
buffers, aliasing, concurrency, effects or external code are covered. Input
intervals are assumptions and must be established independently by a caller.
There is no verified source-to-IR, IR-to-C, or C-to-machine-code translation,
and no claim about all of Rivet's native or interpreted programs.
