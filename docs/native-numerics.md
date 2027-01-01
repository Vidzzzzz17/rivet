# Checked native numerics (Alpha 25)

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
No f32, complex/decimal arithmetic, math library, SIMD API or reproducibility
across arbitrary floating-point environments is claimed.

## Benchmark

```sh
python -m benchmarks.numerics --iterations 5000000 --runs 5
```

The harness compares identical binary64 recurrences with a finiteness check
after each multiply and addition, against C and available Rust, requiring the
same binary64 result as the Python reference. It measures fresh process medians
including startup and alternates sample order. One workload does not prove
language-wide speed superiority.
