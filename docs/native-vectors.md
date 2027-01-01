# Native owned vectors (alpha 23)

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
For copyable elements, element access copies the value, not a reference into storage. A later growth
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

Alpha 21 permits nested uniquely owned values, including `Vec[bytes]`,
`Vec[Vec[i64]]` and deeper nested vectors within the native type nesting
limit. Use explicit ownership transfer:

```rivet
let messages:Vec[bytes]=vec()
let text=bytes_from("hello")
push(&mut messages,move(text))
let recovered=pop(&mut messages)
say_utf8(&recovered)
```

An owned element is never implicitly copied: `push` requires
`move(local_owner)`, and `pop` requires an owned let binding or return.
Moving a descriptor transfers its allocation without copying the payload;
`pop` clears the vacated slot. `clear` recursively drops initialized
children while retaining the outer capacity; lexical exits recursively
drop the entire tree. Copyable vectors keep their original fast paths.
Indexed reads/writes, slices and bulk copies/fills of owned elements
remain rejected as ownership copies. Alpha 24 permits explicit projected borrows such as &mut v[i] with whole-root loans.
To edit a child, pop it, mutate it locally, then move it back.
Alpha 22 permits [owned record fields](native-owned-records.md), including vectors as fields. Alpha 23 supports vectors of owned records and owned enums, including nested vectors, with concrete typed destruction. Escaping borrows, raw pointers, shared ownership and recursive nominal layouts are not supported yet. The runtime enforces a 16 MiB allocation limit per vector; logical
length and capacity count elements, not bytes. Growth doubles capacity up to
the limit, avoiding a reallocation on every append. `clear` retains the
allocation. Allocation failure and out-of-bounds accesses trap.

Library exports and isolated worker functions continue to prohibit owned heap
effects. This does not claim full Rust lifetimes, arbitrary owned data types,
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

## Alpha 42: owned element replacement

Use `let prior=replace_owned(&mut items[index],move(new))` to exchange an owned vector element without changing vector length or capacity. See [owned replacement rules](native-owned-records.md#alpha-42-replace-an-owned-subvalue).

## Alpha 53: checked indexed removal

`remove_at(&mut items, index)` transfers one selected value and shifts the
remaining suffix to retain order (O(n) in the number of trailing elements).
`swap_remove(&mut items, index)` instead fills the gap with the last item
(O(1) element relocations); it does not preserve order. Both shrink length by
one, retain capacity, and return the old item. The index is an i64 evaluated
once under an exclusive borrow, checked against initialized length before
any mutation. Empty/out-of-range indices trap. For uniquely owned element
types, bind or return the result explicitly. There is no exposed hole or
duplicate owner, including in vectors of records, enums, and nested vectors.

```rivet
let items:Vec[i64]=vec()
push(&mut items,10)
push(&mut items,20)
push(&mut items,30)
say remove_at(&mut items,1)  # 20
say swap_remove(&mut items,0)  # 10
say items[0]  # 30
```

These are native operations, not managed list aliases. Mutation is forbidden
in contracts, pure workers and restricted library exports. Outstanding
conflicting borrows are rejected. Arbitrary indexed ownership holes or
escaping references remain outside this feature.

## Alpha 54: checked indexed insertion

Use `insert_at(&mut items, index, item)` to insert before an existing position,
or at length to append. Returns the new length. The index must be an i64 in
the inclusive range 0..length; it is checked before evaluating the item.
The exclusive loan remains active across both arguments. For owned elements,
pass `move(local_owner)`; no implicit copies are made.

The runtime reserves capacity before relocating the initialized suffix
with overlap-safe movement. It installs the item before incrementing length.
Front and middle insertion move the trailing elements (O(n)); end insertion
is amortized O(1) with geometric reserve. No arbitrary holes or escaped
references are exposed. Bounds and allocation failures trap, as for push.

```rivet
let items:Vec[i64]=vec()
insert_at(&mut items,0,10)
insert_at(&mut items,1,30)
insert_at(&mut items,1,20)
say items[1]  # 20
```
