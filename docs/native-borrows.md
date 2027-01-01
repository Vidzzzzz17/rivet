# Call-scoped borrowing (Rivet 1.2 alpha 24)

The native subset adds reference **parameters** rooted in a local scalar,
record, fixed array or scoped owned heap buffer. These references are not first-class values.
A normal value parameter receives a copy (owned `bytes` instead require `move()`); `&T` reads the original and
`&mut T` allows updates to the original.

```rivet
fn swap(a: &mut i64, b: &mut i64): i64
    ensures a == old(b)
    ensures b == old(a)
    let value = a
    a = b
    b = value
    return a + b
end

let a = 4
let b = 9
say swap(&mut a, &mut b)
say a
say b
```

Output: 13, 9, 4. The same binding can be borrowed again after the call
returns. `old(a)` is an entry-value snapshot, not another reference.

## Rules enforced during native compilation

- The reference must be an explicitly marked call argument of the exact
  target type and mutability. `&x` can satisfy only a shared parameter;
  `&mut x` can satisfy only an exclusive parameter.
- Multiple simultaneous shared loans of one binding are permitted. Any
  simultaneous loan of a binding with an exclusive loan is rejected.
- Loans begin when each argument is processed left-to-right and remain
  active through the call. Later evaluation cannot read an exclusively
  loaned root or perform a conflicting nested borrow. An earlier
  by-value copy is independent of subsequent loans.
- A whole local variable or parameter, nested field path or checked array/vector/bytes/slice element can be borrowed. Every such projection locks its entire root before evaluating any index. Temporaries, globals and literals cannot be borrowed.
- Shared parameters are read-only, including nested fields and arrays.
  Reborrowing a shared parameter as mutable is rejected. Reborrowing an
  exclusive parameter is allowed, subject to the same loan rules.
- References cannot be stored in arrays or records. Alpha 35 supports [explicit input-derived returned references and inferred lexical bindings](native-views.md#alpha-35-explicit-input-derived-reference-returns). Alpha 26 permits [input-derived borrowed slice returns](native-views.md#alpha-26-return-borrowed-subranges); Alpha 29 adds [explicit return-source relationships](native-views.md#alpha-29-explicit-returned-slice-origin).
  A bare parameter read yields a copy of the pointed-to scalar or record/array value; heap buffers cannot be copied. A bare
  `&value` outside a direct reference argument is rejected. No pointer
  arithmetic, null references, unsafe casts or external FFI.
- Contracts can read borrowed arguments and take entry-value snapshots.
  They cannot perform I/O or call another user function.

These restrictions mean that valid programs cannot manufacture dangling
references through the exposed reference operations and that simultaneous
mutable loans of the same root are rejected. Reference arguments become
typed C pointers to lexical locals/parameters, with const pointers for
shared access. This is a deliberately limited static loan checker, not a
proof of the entire compiler or a complete Rust borrow checker. It does
not yet handle general ownership/lifetime inference, persistent references, disjoint field splitting,
generic lifetimes, general shared-memory concurrency or foreign pointers. Bounded concrete recursion and isolated scalar thread pairs are described in [native-runtime.md](native-runtime.md).

Try `python -m rivet native-check examples/systems/borrows.rvt` or build
the example with `python -m rivet build examples/systems/borrows.rvt`.

Alpha 19 extends the native loan checker with [lexical borrowed views](native-views.md),
which hold a whole-root loan in the declaring block. General interprocedural
reference values and escaping borrows are still unsupported.

## Projected loans (Alpha 24)

```rivet
struct Packet
    field data:bytes
end
let packets:Vec[Packet]=vec()
let text=bytes_from("hello")
let packet=Packet(move(text))
push(&mut packets,move(packet))
say_utf8(&packets[0].data)
let more=bytes_from(" world")
append_bytes(&mut packets[0].data,&more)
say_utf8(&packets[0].data)
```

The projected address is bounds-checked and materialized exactly once in
left-to-right argument order. The owner and payload remain in place (no pop,
move or allocation to borrow). An exclusive projection forbids every other
loan of its entire root, even disjoint fields. Shared projections can coexist
but prevent mutation/growth/movement of the root. All index expressions and
later arguments execute with the root loan active. A lexical view of a
projected copyable-element container retains the root loan for its block.
No projection into an enum union, arbitrary pointer, escaping return
reference or independently stored borrowed child is permitted.

See [projected_borrows.rvt](../examples/systems/projected_borrows.rvt).

## Measured projected mutation

Run `python -m benchmarks.projected --iterations 1000000 --runs 5`.
This compares in-place projected mutation to the previous remove/mutate/restore
pattern on identical nested Rivet vectors, and checks the exact result against
C and Rust implementations when installed. Local Linux GCC 14.2, 5 fresh
process samples: projected 3.066 ms, remove/restore 10.627 ms, C 3.002 ms;
all checksums 1,000,000, a 3.47× improvement over the Rivet workaround for
this workload. Rust unavailable locally; CI requires it. Initialization
and process startup included; not a general language performance ranking.
