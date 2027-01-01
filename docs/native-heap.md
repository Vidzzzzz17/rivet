# Scoped owned heap byte buffers (Rivet 1.2 alpha 5)

```rivet
fn fill(data: &mut bytes): i64
    for i in 0..len(data)
        data[i] = u8(i % 256)
    end
    return len(data)
end

let data: bytes = buffer(4096)
say fill(&mut data)
say data[4095]
```

The native compiler creates a zero-initialized runtime-sized heap allocation.
Lengths must be i64 in 0..16,777,216 bytes. Allocation failure, invalid length
and negative/out-of-range indices trap with a source line instead of
accessing memory outside the allocation. A zero-length buffer owns a minimal
allocation but has no accessible elements.

## Ownership rules

- `buffer(n)` is allowed only as the immediate initializer of a local
  `let`; optional annotation must be `bytes`. Each buffer has one owner.
- Buffers cannot be copied, reassigned or embedded into records/arrays.
  Explicit transfers may initialize a new local, pass into an owned
  `bytes` parameter, or return a `bytes` result. There is no explicit free
  or resize operation.
- `&bytes` and `&mut bytes` function parameters borrow the existing buffer;
  the same shared/exclusive call-scoped loan rules apply as for records.
  Borrowing cannot transfer ownership or escape the call.
- `len(buffer)`, checked reads, assignments and compound assignments are
  supported. Only u8 values may be stored, and a shared borrow cannot write.
- All owned buffers free in reverse declaration order on lexical scope exit,
  including normal loop completion, break, continue, and early function
  return. The compiler emits cleanup before each control transfer. A runtime
  contract failure or trap terminates the process; the OS reclaims its
  allocations (there is no exception unwinding in the native subset).
- Contracts may inspect borrowed buffers and lengths. `old(buffer)` is
  rejected because a deep snapshot is not implemented.

The generated C uses checked allocation and lexical cleanup. `RIVET_TRACK_HEAP`
is an optional generated-C compile macro that checks balanced allocation/drop
counts on successful exit. The tests compile a nested control-flow fixture
with this macro and test checked faults. It does not constitute formal
verification or general Rust-style move/lifetime analysis; resizing, general allocation, concurrency, persistent loans and
foreign pointers remain future work.

Try `python -m rivet build examples/systems/heap.rvt`.

## Affine transfers

```rivet
fn consume(x: bytes): i64
    return len(x)
end
let a = buffer(100)
let b = move(a)
say consume(move(b))
```

`move(owner)` transfers the allocation descriptor and empties the original.
The original name cannot be read, written, borrowed or moved again. A function
with a `bytes` parameter requires an explicit move of a named local owner.
A `bytes` return accepts `move(local)`, `buffer(n)`, or an already-owned
function result. The caller must bind/return that result. Unmoved parameters
and locals are dropped automatically. A moved descriptor is skipped during
cleanup. Borrowed values cannot be moved; transfers during active loans are
compile-time errors.

Control flow uses conservative possible-move tracking: if any branch can
consume an owner, subsequent use is rejected. Alternate branches may each
transfer the same original independently. Moves from outside an active
repeating loop are rejected; per-iteration owners can transfer. No implicit
reinitialization of moved bindings, generalized move joins, ownership in fixed arrays, persistent references, or proof of the compiler. Alpha 22 supports [move-only record fields](native-owned-records.md).
