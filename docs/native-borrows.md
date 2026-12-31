# Call-scoped borrowing (Rivet 1.2 alpha 3)

The native subset adds reference **parameters** for a whole local scalar,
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
- Only a whole local variable or parameter can be borrowed. No borrowing
  nested field paths, temporaries, globals, array elements or literals.
- Shared parameters are read-only, including nested fields and arrays.
  Reborrowing a shared parameter as mutable is rejected. Reborrowing an
  exclusive parameter is allowed, subject to the same loan rules.
- No references in local declarations, arrays, records or return types.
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
not yet handle general ownership/lifetime inference, persistent references, field splitting,
generic lifetimes, general shared-memory concurrency or foreign pointers. Bounded concrete recursion and isolated scalar thread pairs are described in [native-runtime.md](native-runtime.md).

Try `python -m rivet native-check examples/systems/borrows.rvt` or build
the example with `python -m rivet build examples/systems/borrows.rvt`.

Alpha 19 extends the native loan checker with [lexical borrowed views](native-views.md),
which hold a whole-root loan in the declaring block. General interprocedural
reference values and escaping borrows are still unsupported.
