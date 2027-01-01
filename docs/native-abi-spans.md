# Checked numeric slice C ABI exports (Alpha 47)

Native shared libraries can export functions which borrow numeric storage
owned by a C-compatible host. The emitted C header is the ABI source of
truth. The host supplies pointer and signed 64-bit **element count**
arguments and an independent pointer to the scalar return value.

```rivet
fn total(values:&Slice[i64]):i64
    let sum=0
    for i in 0..len(values)
        sum+=values[i]
    end
    return sum
end
```

This exports the following signature:

```c
int32_t rivet_total(const int64_t *a0, int64_t n0, int64_t *out);
```

The supported numeric slice elements are u8, i16/u16, i32/u32, i64 and f64,
using the corresponding fixed-width C integers or binary64 double. Shared
slices use const pointers; exclusive slices use writable pointers. Up to 16
source parameters may mix scalar and numeric slice arguments; results
remain scalar. Empty spans are canonicalized to NULL/0, regardless of the
host pointer. Direct vector/buffer descriptors, bool slices, nominal
layouts, arbitrary pointers and borrowed/owned results are not exported.

## Boundary validation

Before running Rivet or dereferencing span data, the entry wrapper checks:

- Count in 0 through 16 MiB divided by the element width.
- Non-NULL, naturally aligned pointers for nonempty slices and scalar output.
- Address-range arithmetic does not wrap uintptr_t.
- No overlap between two spans when either is mutable. Shared spans may overlap.
- Scalar output does not overlap any nonempty span.
- Valid scalar bool/f64 values and finite values in every nonempty f64 span
  before running the function (after all pointer/range checks).

The ordinary compiler enforces lexical borrow rules inside the function.
Pure helpers may reborrow, create checked subviews, split mutable slices and create checked disjoint range pairs. Non-finite f64 computations trap; mutable f64 results are also
checked before returning success. All library functions remain free of
owned heap allocation, foreign calls, I/O, detached or parallel worker
effects, general references and escaping borrowed results.

## Status and host obligations

The scalar out pointer is written only on success. Status 0 is success,
1 is invalid arguments (no user function executed), 2 is a contained Rivet
trap, 3 is an active same-thread trap context. A trap can occur after some
valid writes to mutable slices: **these writes are not rolled back**.
Subsequent independent calls can still succeed. Thread-local trap frames
allow independent host calls on disjoint storage. The host is responsible
for synchronization across simultaneous calls.

These checks cannot prove that a non-null external pointer really points
to a live sufficiently large allocation or is readable/writable. The host
must supply correctly typed, initialized, aligned, live storage of the
declared length; it must not free, resize or mutate it concurrently.
Invalid external pointers, hostile hosts, OS faults and stack exhaustion
are outside containment. Long-running functions can block indefinitely.
There is no automatic ownership transfer or stable ABI promise yet.

```sh
rivet build-lib examples/systems/checked_spans.rvt --export total --export scale -o checked-spans.so
rivet abi-header examples/systems/checked_spans.rvt --export total --export scale > checked-spans.h
```

Use .dll on Windows and .dylib on macOS. The preview package includes the
actual shared library and matching header. Tests load the native shared
library from a C-compatible host, compile the generated header in C with
UBSan on Linux, exercise invalid ranges/aliases, finite-input checks,
partial-write traps and parallel independent host calls.
