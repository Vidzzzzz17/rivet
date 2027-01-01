# Scoped native atomic cells (Alpha 43)

Rivet can share an explicit atomic signed 64-bit cell between two joined
native workers without sharing ordinary mutable data. On POSIX targets
it uses C11 atomic operations; Windows uses 64-bit Interlocked operations.
All operations use sequentially consistent semantics. Lock-free
implementation on every processor or toolchain is not promised.

```rivet
fn count(cell:&AtomicI64, n:i64):i64
    for i in 0..n
        let previous = atomic_add(&cell,1)
    end
    return worker_lane()
end

let cell = atomic_i64(0)
let lanes = atomic_pair(&cell,count,10000,count,10000)
say lanes[0]
say lanes[1]
say atomic_read(&cell)
```

Expected output: 1, 0, 20000. The first callback runs on a started native
OS worker and the second on the calling thread. Both finish before the
pair returns. Worker result order is fixed; ordering of actual atomic
operations is not deterministic.

| Operation | Result |
| --- | --- |
| `atomic_i64(initial)` | New uniquely owned AtomicI64. |
| `atomic_read(&cell)` | Current atomic i64. |
| `atomic_exchange(&cell, value)` | Previous value; installs value atomically. |
| `atomic_compare_exchange(&cell, expected, desired)` | true if exactly the expected value was observed and replaced; false otherwise. |
| `atomic_add(&cell, delta)` | Previous value; atomically installs checked sum. |
| `atomic_pair(&cell, first, x, second, y)` | Two scalar worker results, in invocation order. |

Each worker has exact signature `fn(cell:&AtomicI64,n:i64):i64`.
Atomic arithmetic traps on an observed overflow without computing or
storing an overflowing signed value. Fetch-add uses a compare-exchange
retry loop, recomputing after contention. A valid racing operation may
have completed before a different worker detects an overflow and traps:
a pair is not a transaction, and fatal native traps terminate the process.

## Ownership and effect boundary

AtomicI64 is a standalone move-only owner. A uniquely allocated atomic
cell remains at one address; moving its descriptor transfers ownership
without copying or relocating the atomic object. Non-atomic direct
read/write, copying and storage inside vectors/records/enums are not
available. Explicit `&AtomicI64` is a shared borrow permitting only the
atomic intrinsics. The pair retains that borrow while evaluating other
arguments and throughout both workers; the owner cannot move/drop during
it. No detached workers exist. Ordinary lexical scope exit releases the
cell after joins; allocation cleanup is checked in native tests.

The statically reviewed worker call graph permits scalar computations and
atomic operations on shared atomic parameters. It rejects general borrowed
or owned parameters/results, allocations, I/O, nested parallel work,
foreign calls and escaping references. Scalar-only legacy parallel pairs
and C export libraries retain their original stricter rules. Atomic
operations are not allowed in contracts or scoped TCP handlers.
This is not a generalized async runtime, mutex system, memory-order
configuration, arbitrary thread spawning or concurrency proof.

```sh
rivet build examples/systems/atomic_pair.rvt -o atomic-pair
./atomic-pair
```

The packaged example additionally exercises compare-exchange and prints
1, 0, 20000, true, 42 on separate lines. The native test suite checks
200,000 total contended increments per test process, one-winner
compare-exchange races, boundary/overflow handling, module and generic
ownership calls, static rejects and Linux UBSan/tracked heap balance.
