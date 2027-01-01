# Ordered native parallel mapping (Alpha 44)

Rivet's native compiler supports a bounded, synchronous data-parallel map.
It reads an immutable i64 vector or slice and returns a newly owned
`Vec[i64]` of the same length, in source order.

```rivet
fn square(x:i64):i64 = x*x
let values:Vec[i64] = vec()
for i in 0..12
    let n = push(&mut values,i)
end
let squares = parallel_map(&values,square,4)
say squares[11] # 121
```

Use `parallel_map(&values,worker,lanes)`,
`parallel_map(view(&values,start,end),worker,lanes)` or pass a shared
reborrow of a named i64 slice. The lane count must be 1 through 8, even for
empty inputs. The compiler accepts a declared native `fn(i64):i64` worker.
It rejects transitive I/O, foreign calls, allocation, general borrowed/owned
parameters or results, nested worker calls, atomic operations and
`worker_lane()`. Return values cannot depend on worker scheduling.
The worker can still trap on failed contracts or checked arithmetic.

The input is shared-loaned before later arguments are evaluated; resizing,
moving or mutating that storage during the invocation is rejected. The
runtime divides the initialized input into contiguous chunks differing by
at most one element. Each active lane writes only its matching disjoint
output chunk. It starts up to seven OS threads, computes one chunk on the
calling thread and joins every worker before returning the owner. Empty
inputs create no threads; inputs shorter than the requested lanes use only
one lane per element. The output is separately allocated, with the usual
16 MiB native vector allocation limit. Allocation and worker-start or join
failures trap the standalone process. There are no detached threads,
timeouts, cancellation, arbitrary mutation or task pools.

Test coverage includes eight actual concurrent C-runtime lanes meeting at
an atomic barrier (the Rivet map worker itself cannot use atomics), an
independent shuffled integer oracle at all eight lane counts, empty and
short views, helper/module callbacks, move/borrow checks and Linux UBSan.
Thread creation overhead can dominate small inputs; choose lane count
based on measurements for the target workload, not a universal speed claim.

Run the matched checked recurrence benchmark (POSIX, optionally Rust):

```sh
python -m benchmarks.parallel_map --runs 5 --require-rust
```

The benchmark verifies the result sum independently and reports one- and
four-lane process times for Rivet, C and Rust. Remove `--require-rust` only
if Rust is not installed; it then reports the available baselines.
