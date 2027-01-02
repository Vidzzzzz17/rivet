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

## Checked binary integer encoding (Alpha 63)

Native file formats and network protocols can decode and encode unsigned
16- and 32-bit fields without making intermediate buffers or relying on a
machine's byte order.

```rivet
let packet = buffer(6)
store_u16_be(&mut packet, 0, u16(4660))
store_u32_le(&mut packet, 2, u32(305419896))
say load_u16_be(&packet, 0)
say load_u32_le(&packet, 2)
```

| Native load (returns typed value) | Native store (returns bytes written as i64) |
| --- | --- |
| `load_u16_le(&data, offset)` | `store_u16_le(&mut data, offset, u16(value))` |
| `load_u16_be(&data, offset)` | `store_u16_be(&mut data, offset, u16(value))` |
| `load_u32_le(&data, offset)` | `store_u32_le(&mut data, offset, u32(value))` |
| `load_u32_be(&data, offset)` | `store_u32_be(&mut data, offset, u32(value))` |

The signed i64 offset is measured in bytes from the start of the supplied
buffer or view, not the original allocation. The native runtime checks the
entire field before accessing any bytes; negative, oversized, empty or
out-of-bounds ranges trap with a source line. A rejected store does not
partially write a field. Unaligned byte offsets are valid. There is no
allocation, implicit numeric narrowing, growth or host-endian dependency.

```rivet
let bytes = buffer(8)
if true
    let part = view(&mut bytes, 2, 6)
    store_u32_be(&mut part, 0, u32(4294967295))
    say load_u32_be(&part, 0)
end
say load_u32_be(&bytes, 2)
```

Accepts explicit shared/exclusive `bytes` borrows, named byte slice
reborrows, or temporary byte views (including fixed u8 arrays and Vec[u8]
via view). Loans are held while evaluating later arguments. Existing
aliasing and lifetime restrictions apply. These deterministic bounded
memory operations are available in ordinary native functions and TCP
handlers; they are not enabled in contracts, isolated workers or native
scalar/slice C ABI exports in this alpha. Managed interpreter/VM support
is not claimed.

## Checked 64-bit binary fields (Alpha 64)

The eight-byte counterparts extend the preceding native binary field API:

| Native load | Native store |
| --- | --- |
| `load_i64_le(&data, offset)` | `store_i64_le(&mut data, offset, i64value)` |
| `load_i64_be(&data, offset)` | `store_i64_be(&mut data, offset, i64value)` |
| `load_f64_le(&data, offset)` | `store_f64_le(&mut data, offset, f64value)` |
| `load_f64_be(&data, offset)` | `store_f64_be(&mut data, offset, f64value)` |

```rivet
let record = buffer(16)
store_i64_be(&mut record, 0, -9223372036854775808)
store_f64_le(&mut record, 8, -0.0)
say load_i64_be(&record, 0)
say load_f64_le(&record, 8)
```

Signed fields use the standard two's-complement i64 wire representation
for all 64 bits, including the most negative value. Floating fields use
IEEE 754 binary64 object encoding on hosts with compatible double and
uint64_t representation; the native format assertion and representative
runtime layout checks fail closed on unsupported hosts. Finite values
including subnormals and negative zero are preserved exactly. Exponent
bits indicating infinity or any NaN payload trap before interpreting
them as a float. The checked native finite-value policy also applies to
floating stores.

Offsets, explicit byte borrows/views, type checking, bounds traps and
effect restrictions are identical to the smaller field operations.
Stores return 8 and do not grow or allocate the backing buffer, nor
partially write on a failed range or float validation. Decoding never
uses an unaligned typed pointer. These operations are for the native
compiler and do not imply support in the managed VM or unchecked C ABI.

## Native byte sequences (Alpha 65)

Five native operations accept explicit shared byte-buffer or byte-slice
borrows. They operate on arbitrary bytes, including embedded NULs and
values above 127; they do not decode text or allocate copies.

```rivet
let data=bytes_from("Rivet systems")
let prefix=bytes_from("Rivet")
say bytes_starts_with(&data,&prefix)
say bytes_equal(&prefix,view(&data,0,5))
say bytes_compare(&data,&prefix)
say bytes_find(&data,&prefix,0)
say bytes_ends_with(&data,&prefix)
```

Equality and prefix/suffix return bool. Comparison returns -1, 0 or 1
using unsigned lexicographic byte order (a proper prefix sorts before
a longer sequence). Search returns the first matching byte index at or
after start, or -1 if absent. Start must lie in the inclusive range
0..len(data). An empty needle matches at start; needles over 65,536 bytes
trap, even when no match is possible. Empty comparisons never dereference
the underlying data. Search uses Knuth-Morris-Pratt, with worst-case
O(haystack length + needle length) comparisons and at most 256 KiB of
temporary prefix-table storage; an empty or single-byte needle needs no
table. This is not a constant-time secret comparison.

Shared loans remain live throughout the call, including start evaluation.
These operations are native-only, permitted in ordinary native functions
and bounded TCP handlers, not contracts, isolated workers or C ABI exports.

## Native UTF-8 scalar decoding (Alpha 66)

`utf8_validate(&data)` checks the full borrowed byte buffer or span.
`utf8_count(&data)` returns the number of Unicode scalar values, or -1 on
malformed UTF-8. Neither operation allocates or modifies input. The older
`is_utf8(&buffer)` and `say_utf8(&buffer)` use the same strict decoder.

```rivet
let text=bytes_from("नमस्ते 🌍")
let offset=0
let scalar=0
let next=0
while offset<len(text)
    let status=utf8_decode(&text,offset,&mut scalar,&mut next)
    if status!=Utf8Status.Ok
        break
    end
    say scalar
    offset=next
end
```

`utf8_decode` uses an explicit byte offset relative to the borrowed input
(not a scalar index). It returns `Utf8Status.Ok` with the scalar value and
next byte offset, `End` at length, `InvalidOffset` outside 0..length,
or `InvalidEncoding` for malformed or truncated sequences at the requested
offset. On every non-Ok outcome both outputs are unchanged. The output
loans must be distinct and exclusive. It rejects overlong forms, surrogate
values, continuation-start bytes, and scalars above U+10FFFF; valid NUL,
noncharacters and supplementary-plane scalars are accepted. A local
decode does not validate preceding or following bytes. Whole-input
validation and counting are linear; individual decoding examines at most
four bytes. These are scalar operations, not normalization, case folding,
grapheme segmentation or locale collation.

New APIs are native-only, outside contracts, isolated workers and C ABI
exports. Bounded TCP handlers can use them; preexisting `is_utf8` contract
behavior is retained.

## Native UTF-8 scalar encoding (Alpha 67)

`utf8_width(scalar)` returns the required UTF-8 width (1–4 bytes).
`utf8_store(&mut data,offset,scalar)` encodes a Unicode scalar into the
borrowed byte buffer or writable byte span and returns the number of bytes
written. Scalars must be in 0..U+10FFFF, excluding U+D800..U+DFFF.
An invalid scalar or insufficient destination capacity traps before any
mutation, including negative or out-of-range offsets. Unlike append,
store never changes buffer length or allocates.

```rivet
let globe=127757
let data=buffer(utf8_width(globe))
say utf8_store(&mut data,0,globe)
say utf8_validate(&data)
say_utf8(&data)
```

The caller controls exactly where the encoded bytes go. Existing bytes
outside the encoded range are preserved. Encoding does not validate
the surrounding buffer; the caller can validate the whole span after
writing. These native-only operations are excluded from contracts,
isolated workers and native C ABI exports.

## Native integer text conversion (Alpha 68)

```rivet
let text=bytes_from("-8000000000000000")
let value=0
let status=parse_i64(&text,16,&mut value)
if status==IntParseStatus.Ok
    let output=buffer(i64_text_width(value,10))
    format_i64(&mut output,0,value,10)
    say_utf8(&output)
end
```

`parse_i64(&data,radix,&mut value)` accepts an entire borrowed byte
buffer or span in radix 2 through 36, optionally preceded by one ASCII
plus or minus. ASCII digits and letters of either case are accepted.
Whitespace, separators, automatic radix prefixes, embedded NUL and
non-ASCII characters are not accepted. A prefix such as `0x` has no
special meaning. Leading zeros are valid; negative zero is zero.
`IntParseStatus.Ok` updates the output; `InvalidBase`, `InvalidSyntax`,
or `Overflow` leaves it unchanged. Invalid radix takes precedence, and
a syntax error anywhere in the input takes precedence over overflow.
The full signed 64-bit range, including -9223372036854775808, is supported.

`i64_text_width(value,radix)` gives the exact width of canonical lowercase
ASCII representation, including a minus when required. `format_i64(&mut
data,offset,value,radix)` writes that representation and returns its
width. It never writes a terminating NUL or changes the buffer length.
Invalid radix or insufficient space traps before any byte is changed.
No operation copies input bytes, uses locale-dependent conversion, or
allocates heap storage. Formatting needs at most 65 stack bytes.
Native-only APIs are available in ordinary functions and bounded TCP
handlers, outside contracts, isolated workers and C ABI exports.
