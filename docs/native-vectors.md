# Native owned vectors (alpha 15)

Rivet now supports growable, homogeneous `Vec[T]` values in native programs.
They compile into actual heap allocations with contiguous storage; there is no
Python runtime, GC, dynamic dispatch, or boxed element representation.

```rivet
let scores:Vec[i64]=vec()
push(&mut scores,42)
push(&mut scores,7)
scores[1]+=1
say scores[0]
say pop(&mut scores)
say len(scores)
```

The output is 42, 8, 1 on separate lines. An empty `vec()` needs an
explicit `Vec[T]` binding or function return type. Subsequent function results
and explicit moves can infer the type.

| Operation | Meaning |
| --- | --- |
| `len(v)` | element count |
| `capacity(&v)` | allocated element capacity |
| `reserve(&mut v,n)` | ensure at least n elements fit; returns actual capacity |
| `push(&mut v,value)` | append one element, returns new length |
| `pop(&mut v)` | remove and return last element; checked failure if empty |
| `clear(&mut v)` | remove all elements, keep capacity, return zero |
| `v[i]`, `v[i]=x` | checked element read or write |
| `move(v)` | transfer ownership; original cannot be used |

Vectors have one owner, automatic cleanup on normal lexical exit, return,
break and continue, and conservative branch and loop move analysis. Shared
borrows cannot mutate; exclusive borrows prevent conflicting access and moves.
Element access copies the value, not a reference into storage. A later growth
may reallocate storage, but no borrowed element pointer can escape. Checked
indexed assignment revalidates after evaluating the RHS in case a call changed
the vector's length. A checked trap terminates a standalone executable; it is
not a recoverable allocation or bounds exception.

Element types include integer widths, bool, immutable static-backed strings,
records and enums with copyable values, including native generic specializations.
A vector is not a byte buffer, even `Vec[u8]`. Vectors may be passed by explicit
shared/exclusive borrow or explicit move, and returned by move. Generic
functions can use vector annotations:

```rivet
fn append[T](items:&mut Vec[T],value:T):i64 = push(&mut items,value)
let items:Vec[i64]=vec()
append[i64](&mut items,42)
```

There are no nested owned vector elements, vectors in records/enums, escaping
borrows, raw pointers, or shared ownership yet. Payloads must be copyable named
types. The runtime enforces a 16 MiB allocation limit per vector; logical
length and capacity count elements, not bytes. Growth doubles capacity up to
the limit, avoiding a reallocation on every append. `clear` retains the
allocation. Allocation failure and out-of-bounds accesses trap.

Library exports and isolated worker functions continue to prohibit owned heap
effects. This does not claim full Rust lifetimes, ownership of nested containers,
or whole-compiler formal verification.

## Measure allocation and access

```sh
python -m benchmarks.vectors --elements 1000000 --runs 7
python -m rivet build examples/systems/vectors.rvt -o vectors.native
```

The benchmark grows a vector without pre-reservation, pops every item,
and checks the sum against an independent integer oracle before timing.
It compares O2 and O3 Rivet, C, and Rust when installed; CI requires Rust.
A local Linux GCC 14.2 run of 1,000,000 items (seven samples) produced checksum
499999500000, with median fresh-process times of Rivet O2 8.08 ms, O3 8.79 ms
and C O2 8.70 ms; Rust was not installed locally. One workload and one
machine do not establish language-wide superiority.

Alpha 19 also supports [lexical zero-copy vector views](native-views.md).
The entire vector remains borrowed until the declaring block ends, preventing
reallocation, mutation or transfer that could invalidate its elements.
