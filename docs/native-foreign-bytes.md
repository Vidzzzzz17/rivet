# Borrowed byte-span C adapters (Alpha 39)

Rivet can pass initialized byte storage directly to an explicitly trusted,
locally linked C adapter. It does not copy the buffer, export its allocation
descriptor, or expose a raw pointer to Rivet code. The adapter ABI expands
each byte-span parameter into a pointer and signed 64-bit length.

```rivet
extern fn total(data:&bytes):i64 as rivet_ffi_byte_total
extern fn fill(data:&mut Slice[u8],value:u8):i64 as rivet_ffi_byte_fill

let data = buffer(4)
say fill(view(&mut data,1,3),u8(21))
say total(&data)
```

The corresponding C implementation is:

```c
#include <stdint.h>
int64_t rivet_ffi_byte_total(const uint8_t *data, int64_t length) {
    int64_t total = 0;
    for (int64_t i=0; i<length; ++i) total += data[i];
    return total;
}
int64_t rivet_ffi_byte_fill(uint8_t *data, int64_t length, uint8_t value) {
    for (int64_t i=0; i<length; ++i) data[i] = value;
    return length;
}
```

| Rivet parameter | Consecutive C ABI parameters |
| --- | --- |
| `&bytes` or `&Slice[u8]` | `const uint8_t *, int64_t` |
| `&mut bytes` or `&mut Slice[u8]` | `uint8_t *, int64_t` |
| Existing scalar types | Existing fixed-width scalar ABI |

A span length is derived from a checked native buffer or lexical slice,
not from an unrelated caller-provided integer; it is guarded to 0–16 MiB.
An empty span always passes NULL and zero. Nonempty spans include exactly
the initialized bytes, not capacity; any subrange uses the existing bounds
checks. A C adapter cannot resize the Rivet allocation, transfer ownership,
or return a Rivet pointer or slice. A multi-span adapter receives pairs in
the same order as the Rivet parameters. It must validate the lengths before
copying between unequal spans. Return values remain explicit scalars;
existing checked bool and f64 result rules apply.

## Trust and lifetimes

The ordinary Rivet static borrow checker retains every argument loan until
the adapter call returns. Conflicting exclusive loans, later argument
resizes/moves, mutable borrowing of shared views, and unsupported parameter
or return types are rejected. Named views, checked projected fields,
returned references, module-linked declarations and concrete generic
wrappers are supported. Contracts, parallel workers, scoped TCP handlers
and checked scalar export libraries cannot invoke foreign code.

This is **trusted C interop, not a C sandbox or memory-safety proof**.
The programmer must verify the matching C signature and implementation.
The adapter must not retain pointers, access outside the initialized
span, modify shared bytes, call free/realloc, cast away const, or otherwise
violate its short-lived borrow. Errors in C can still corrupt memory or
terminate the process. No arbitrary raw pointers, general structured ABI,
foreign callbacks, dynamically loaded libraries or buffer exports are
provided by this milestone.

```sh
rivet build examples/systems/foreign_bytes.rvt --link-c examples/systems/foreign_bytes.c -o foreign-bytes
./foreign-bytes
```

Expected output: 2, 42, then 0, 21, 21, 0 on separate lines. The native
preview package contains the real linked example. Tests exercise actual C
adapters at all five optimization levels, zero-length spans, multiple
buffers, module and generic calls, static alias rejection and UBSan.

Alpha 46 generalizes the pointer/element-count boundary to [typed numeric vectors and slices](native-foreign-spans.md). Existing byte adapters are unchanged.
