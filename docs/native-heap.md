# Scoped owned heap byte buffers (Rivet 1.2 alpha 4)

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
- Buffers cannot be copied, reassigned, embedded into records/arrays, returned,
  or passed by value. There is no explicit free or resize operation.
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
verification or general Rust-style move/lifetime analysis; ownership
transfer, resizing, general allocation, concurrency, persistent loans and
foreign pointers remain future work.

Try `python -m rivet build examples/systems/heap.rvt`.
