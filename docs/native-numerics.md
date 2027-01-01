# Checked native numerics (Alpha 25–27)

Rivet now supports finite binary64 floating-point values in its native compiler.
This extends real machine-code workloads to measurement, statistics and numerical
algorithms, without changing the native checked integer division policy.

```rivet
fn mean(values: &Slice[f64]): f64
    requires len(values) > 0
    let total = 0.0
    for i in 0..len(values)
        total += values[i]
    end
    return total / f64(len(values))
end

let values = [1.5, 2.5, 5.0]
say mean(view(&values, 0, len(values)))
```

Output: `3`. Build and run the longer demonstration with
`python -m rivet build examples/systems/numerics.rvt -o numerics`.

## Value and operator rules

- `f64` uses C binary64 `double` (53 bits of significand precision). Decimal
  literals and scientific notation (`1.25e3`, `5E-4`) are parsed to binary64;
  generated C uses exact hexadecimal floating constants. Non-finite literals
  are rejected. Integers remain i64 by default.
- `+`, `-`, `*`, `/`, unary plus/minus and the six comparisons require
  f64 operands. Arithmetic checks each rounded result for finiteness; division
  by either sign of zero traps. Modulo and integer-only intrinsics reject f64.
  Underflow and ordinary rounding are permitted, including signed zero and
  subnormal values. This is not decimal fixed-point or exact arithmetic.
- No implicit conversion: `f64(42)` explicitly converts an integer, possibly
  rounding for values beyond 53 bits of precision. `i64(-4.75)` truncates
  toward zero to -4; the representable input interval is [-2^63, 2^63).
  Conversion outside that interval traps before a C cast. Narrow integer types
  require a separate checked integer conversion.
- `say` uses 17 significant decimal digits, enough for finite binary64
  round trips under the normal host rounding environment.
- Scalars, local inference, homogeneous fixed arrays, vectors, slice views,
  records, enums, generic functions and generic data types accept f64.
  `sum_range` remains integer-only; explicit checked floating loops preserve
  operation order. No floating arithmetic is covered by affine integer proofs.

## C ABI and optimizer

Scalar C ABI exports may accept and return `double`. Non-finite external
arguments are rejected with status 1; a checked numeric failure returns status
2 and leaves output untouched. Valid subsequent calls still work. This assumes
a valid writable output pointer and normal IEEE binary64 host environment:
round-to-nearest, masked floating exceptions, and subnormals enabled. A host
that deliberately alters that environment is outside this contract.

The native build disables floating-point contraction (`-ffp-contract=off`);
fast math or finite-only math is rejected at C compilation. If compiling emitted
C yourself, use C11, normal binary64 evaluation and the same contraction flag.
The host C compiler remains trusted; this is not a verified numerical backend.
No f32, complex/decimal arithmetic, SIMD API or reproducibility
across arbitrary floating-point environments is claimed.

## Alpha 27: native mathematical operations

All 22 functions accept explicit f64 arguments and return f64. No implicit
integer conversion is introduced. These are native-only compiler intrinsics,
not names added to the managed interpreter/VM. They are pure with respect
to Rivet state and usable in runtime contracts, generic specializations and
isolated native workers.

| Functions | Meaning and checked domain |
| --- | --- |
| `f64_abs(x)`, `f64_floor(x)`, `f64_ceil(x)`, `f64_trunc(x)`, `f64_round(x)` | Absolute value, floor, ceiling, truncation toward zero, nearest with halfway cases away from zero |
| `f64_sqrt(x)` | Square root; x >= 0, including either signed zero |
| `f64_sin(x)`, `f64_cos(x)`, `f64_tan(x)` | Trigonometry in radians |
| `f64_asin(x)`, `f64_acos(x)`, `f64_atan(x)`, `f64_atan2(y,x)` | Inverse trigonometry in radians; asin/acos require x in [-1,1]; atan2 uses platform libm quadrant conventions |
| `f64_exp(x)`, `f64_log(x)`, `f64_log10(x)` | Exponential, natural and base-10 logarithms; logs require x > 0 |
| `f64_pow(x,y)` | Real power; negative bases require integer exponents; zero to negative power rejected; 0^0 is 1 |
| `f64_hypot(x,y)` | Scaled Euclidean length, avoiding intermediate square overflow/underflow when final result is representable |
| `f64_min(x,y)`, `f64_max(x,y)` | Ordered values; min prefers negative zero and max positive zero when both arguments are zero |
| `f64_clamp(x,lo,hi)` | Clamp to inclusive bounds; reversed bounds trap; preserve x when already inside |
| `f64_fma(x,y,z)` | Explicit fused multiply-add, rounded once; unlike ordinary multiply followed by add, only final value is checked |

Invalid domains and non-finite outputs trap with a source line. Underflow to
zero and representable subnormals remain allowed. Trigonometric functions
operate on the actual rounded binary64 argument (not symbolic multiples of
pi). Accuracy for transcendental functions depends on the host C math
library; cross-platform bit-identical results or correctly rounded
transcendentals are not promised. Host floating-point exception flags and
errno may change when calling an exported numerical function. The host must
retain the supported floating-point environment.

```rivet
fn distance(x:f64, y:f64):f64 = f64_hypot(x,y)
say distance(3.0,4.0)
say f64_hypot(1e308,1e308) > 1e308
```

Output: 5 and true. The second example would overflow if implemented by
squaring both inputs directly. `rivet build` and library builds automatically
link the system math library where required. When compiling emitted C
manually on Unix, place `-lm` after the source/object files and use
`-ffp-contract=off`. No extra package or runtime download is required.
See `examples/systems/math.rvt` for a complete example.

## Benchmark

```sh
python -m benchmarks.numerics --iterations 5000000 --runs 5
```

The harness compares identical binary64 recurrences with a finiteness check
after each multiply and addition, against C and available Rust, requiring the
same binary64 result as the Python reference. It measures fresh process medians
including startup and alternates sample order. One workload does not prove
language-wide speed superiority.

For the Alpha 27 square-root recurrence (same checks and exact expected
binary64 result, compared against C and Rust when installed):

```sh
python -m benchmarks.math_recurrence --iterations 2000000 --runs 5
```
