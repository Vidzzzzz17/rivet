# Typed numeric C span adapters (Alpha 46)

The trusted native C import boundary accepts numeric vectors and lexical
slices without copying their initialized elements. The C adapter receives a
typed pointer and a signed 64-bit **element count**, not a byte count.

```rivet
extern fn sum(values:&Vec[i64]):i64 as rivet_ffi_sum
extern fn scale(values:&mut Slice[f64],factor:f64):bool as rivet_ffi_scale
```

`&Vec[T]` and `&Slice[T]` flatten to `const C_T *, int64_t`;
`&mut Vec[T]` and `&mut Slice[T]` flatten to `C_T *, int64_t`.
The existing `&bytes` and `&mut bytes` ABI is unchanged.

| Rivet element | C element |
| --- | --- |
| u8 | uint8_t |
| i16 / u16 | int16_t / uint16_t |
| i32 / u32 | int32_t / uint32_t |
| i64 | int64_t |
| f64 | double (checked binary64) |

The descriptor's initialized element count is bounded by
`16 MiB / sizeof(C_T)`. Empty spans are exactly NULL and zero, not a
pointer to spare capacity. A fixed array may be exposed using a checked
`view()`, not by directly borrowing its language-specific layout. Multiple
spans expand in parameter order; adapters must check their lengths before
combining them. Projected vector fields, nested checked views, disjoint
`split_at` siblings, named reborrows and generic/module wrappers retain
ordinary native borrow rules through invocation.

## Floating-point boundary

A foreign call executes exactly once. On return, every element in every
mutable f64 span is checked for finiteness before any result can be consumed
or the loans released. A non-finite write traps the process even if the
return value is discarded or indicates an error. This preserves Rivet's
checked finite binary64 model under otherwise correct trusted C behavior.
The scan is linear in the lengths of the mutable f64 spans. Integer spans
need no equivalent scan: every bit pattern of their fixed-width types
represents a valid value. Scalar bool/f64 result checks remain.

Boolean spans, records/enums, strings, resource handles, ownership transfer,
nested owner layouts, raw pointers, direct fixed-array layout and borrowed
returns are not part of this ABI. Contracts, parallel workers, scoped TCP
handlers and checked scalar C exports still reject foreign calls.

## Trust boundary

This is interoperability with **explicitly trusted local C**, not a sandbox,
pointer lifetime proof or validation of arbitrary foreign memory writes. C
must use the exact ABI signature, access only the initialized bounds,
respect shared const pointers, and never free, reallocate or retain borrowed
memory. A corrupting adapter can violate these assumptions; validation of
f64 values does not make arbitrary C safe. No implicit dynamic linking or
structured C ABI exports are introduced here.

```sh
rivet build examples/systems/foreign_spans.rvt --link-c examples/systems/foreign_spans.c -o foreign-spans
./foreign-spans
```

Expected output is 42, true, 3, 7 on separate lines. The linked native
example is included in the checksummed preview package.
