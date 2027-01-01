# Native borrowed views (Alpha 19–26)

Native Rivet now supports **non-owning, zero-copy slices** of local fixed arrays,
owned bytes and vectors. A view is tied to the lexical block that creates it.
The root stays borrowed until that block exits, even after the last use.
No heap allocation or copy is performed when making a view.

```rivet
let nums:Vec[i64]=vec()
push(&mut nums,10)
push(&mut nums,20)
if true
    let part=view(&mut nums,0,2)
    part[1]+=5
    say len(part)
end
say nums[1]
push(&mut nums,30)
```

Output: 2, 25. Start is inclusive; end is exclusive. Bounds and nonempty
indices are checked, as for native arrays and vectors. Empty views are valid.
A view's element type is inferred from its root, including copyable nominal
vector values. Index reads copy individual elements. Mutable views permit
indexed assignment and compound assignment without resizing the root.

## Lifetime and alias rules

- `let part=view(&root,start,end)` holds a shared loan. Multiple shared views
  and reads of the root are allowed; all writes, resizing, exclusive loans and
  ownership transfer of the root are rejected while any shared loan survives.
- `let part=view(&mut root,start,end)` holds an exclusive loan. Direct root
  reads/writes, other views and conflicting calls are rejected.
- The loan begins before start and end are evaluated. Compute bounds that
  access the exclusively borrowed root before creating the view.
- Views may be created from a call-scoped shared or exclusive reference,
  subject to the existing mutability and alias rules.
- A view cannot be implicitly copied, reassigned, stored in a record/vector, or
  passed by ordinary value. Alpha 20 allows explicit reborrows into slice
  parameters and nested subviews, as described below. Local view types are
  inferred; do not annotate local values with Slice[T].
- Lexical scopes release loans automatically. After the block, owners can
  again be moved, resized or mutably borrowed. Nested blocks, loops and early
  returns do not extend a view beyond its lifetime.

This is lexical and call-scoped lifetime checking, not generalized lifetime
inference or field-splitting analysis. Alpha 26 adds input-derived slice returns below. Loans
conservatively cover the whole immediate source, even disjoint slices.
The compiler still rejects unsupported escaping aliases. The native C11
backend emits const or mutable data/length descriptors. Empty views have no
dereferenceable pointer. This is not a formal proof of the whole compiler.

Try `python -m rivet build examples/systems/views.rvt -o views.exe` on Windows,
or use `-o views` on Linux/macOS. Tests cover successful mutation, read-only
access, conflicting aliases/resize/move, escape attempts, bounds, early loop
exits and UBSan/heap balance.

## Alpha 20: views across functions

Declare `&Slice[T]` for shared access or `&mut Slice[T]` for exclusive access.
T is a copyable named element type, including concrete nominal values.
Slice parameters are non-owning data/length descriptors valid for the call.
They may be reborrowed to another native function, including generic and
module-linked functions.

```rivet
fn first[T](items: &Slice[T]): T
    requires len(items) > 0
    return items[0]
end

fn increment(items: &mut Slice[i64]): i64
    requires len(items) > 0
    items[0] += 1
    return items[0]
end

let data = [10, 20, 30]
say increment(view(&mut data, 1, 3))
if true
    let part = view(&data, 0, 2)
    say first[i64](&part)
end
say data[1]
```

Output: 21, 10, 21. A direct view argument holds its source loan only until
the call completes, with all later arguments checked while that loan is
active. A named lexical view passed using `&part` or `&mut part` retains its
original block lifetime. A mutable parent may be reborrowed as shared; a
shared view cannot be reborrowed as mutable. The compiler rejects mismatched
element types, implicit descriptor copies, conflicting argument aliases,
root resizing/moves and unsupported escaping references.

Subview syntax `view(&part, start, end)` or `view(&mut part, start, end)`
selects an initialized subrange of an existing view. The subview holds a
loan on its immediate parent and cannot outlive it. Nested reborrows remain
conservative: simultaneous mutable views of disjoint ranges of the same
parent are not supported. Compute any length needed from an exclusive
source before borrowing it.

Slice parameters can be read in native contracts, but whole-slice
`old(slice)` snapshots are not available. Slice values cannot escape through
fields, enum payloads, owned collections, arbitrary C ABI
exports or isolated parallel workers. Copying individual elements remains
valid.

Run `python -m rivet build examples/systems/view_params.rvt -o view_params.exe`
on Windows. The dedicated regression suite exercises generic functions,
module linking, nested reborrowing, left-to-right argument evaluation,
runtime bounds, and compile-time rejection of aliasing or escaping slices.


## Alpha 26: return borrowed subranges

A function may now return `&Slice[T]` or `&mut Slice[T]` when its
signature has exactly one borrowed slice parameter and no other borrowed
parameters. The result carries the lifetime of that input. This enables
zero-copy windowing functions that work with arrays, owned bytes, vectors
and projected containers.

```rivet
fn tail[T](items: &Slice[T], start: i64): &Slice[T]
    let count = len(items)
    return view(&items, start, count)
end

let data = [10,20,30]
let rest = tail[i64](view(&data,0,3),1)
say rest[0]
```

Output: 20. A returned slice may be the input itself, a subview,
a local view transitively derived from that input, or a call to another
slice-returning function with an input-derived argument. Each return path
is checked. A local array, owned buffer/vector or view rooted in local
storage cannot be returned, even through nested functions or branches.
The element type cannot change; mutability cannot increase.

At the call site a returned slice must be used immediately in a lexical
`let`, as an explicit slice argument to another function, or as an
input-derived return. The source loan is transferred to the binding's
block or the enclosing call rather than ended at the inner function return.
The entire root stays borrowed, including projected containers; an
exclusive input remains exclusive even if the result is shared. Parent
views retain their original loans and cannot be moved or reassigned.
Alpha 26 required a unique input slice for elision. Alpha 29 adds an explicit
single-source relationship for multi-input functions below. General arbitrary
`&T` returns, disjoint mutable loan splitting, persistent stored aliases and
lifetime inference remain unsupported.

```rivet
fn prefix(items: &mut Slice[i64], count: i64): &mut Slice[i64]
    return view(&mut items,0,count)
end
let data=[10,20,30]
if true
    let head=prefix(view(&mut data,0,3),2)
    head[1]+=22
end
say data[1]
```

Output: 42. The data becomes accessible only when the returned exclusive
view leaves its caller block. C11 lowering returns a checked data/length
descriptor by value, not a pointer to a local descriptor or a copy of the
elements. Empty slices have a null data pointer and checked zero length.
No external C ABI slice exports or generalized borrow-checker proof are
claimed.

Run the checked example with `python -m rivet build examples/systems/borrowed_returns.rvt -o borrowed`.
Compare returned slices, direct lexical views and owned byte copies with
`python -m benchmarks.slice_returns --passes 5000 --runs 5`. All variants,
including installed C/Rust, must produce the same checksum; actual
performance depends on compiler and workload, even without a copy.

## Alpha 29: explicit returned slice origin

When a function has several borrowed inputs (or returns a slice directly from
a borrowed container), make the backing storage explicit with `from input`
after the return type.

```rivet
fn tail[T](items:&Slice[T], scratch:&mut bytes, start:i64):&Slice[T] from items
    resize(&mut scratch,1)
    return view(&items,start,len(items))
end
let values=[10,20,30]
let scratch=buffer(0)
let part=tail[i64](view(&values,0,3),&mut scratch,1)
resize(&mut scratch,4)
say part[0]
```

Output: 20. The read-only result borrows `values`; the unrelated exclusive
loan of `scratch` ends after the call, so resize is permitted while the
result is live. Every argument remains borrowed throughout the invocation
and later argument evaluation, preserving the existing conflict checks.
Same-root shared loans are counted; any overlapping exclusive loan is still
rejected, even if its argument is not the return source.

The named source must be a borrowed slice, fixed array, owned buffer/vector
or record parameter. A borrowed record can provide a slice of a projected
container; the caller's entire root remains loaned. The concrete element type
and mutability are checked on every return. Elision retains the old rule:
exactly one input slice and no other borrowed input. Explicit syntax supports
additional borrowed inputs of otherwise valid types. It does not permit
returning from multiple alternative origins, local/owned by-value inputs,
escaping an arbitrary `&T`, or increasing mutability.

```rivet
fn head(items:&mut Vec[i64], count:i64):&mut Slice[i64] from items
    return view(&mut items,0,count)
end
let values:Vec[i64]=vec()
push(&mut values,21)
if true
    let first=head(&mut values,1)
    first[0]=42
end
push(&mut values,8)
say values[0]
```

Output: 42. The result points into the caller's actual vector. It is a C
data/length descriptor returned by value; the elements are not copied.
Every return path, including nested calls and local reborrows, is checked
against the designated input. A mutable source used for a shared result
still conservatively retains the exclusive caller loan. Returning a borrowed
slice from a local owner is rejected even through a nested helper. Returned
slices still cannot be stored in records or vectors, reassigned, implicitly
copied or exported through the scalar C ABI.

Native generic specialization, module-linked functions and expression-bodied
functions preserve `from input`. The parser accepts this native-only syntax,
not a managed interpreter/VM feature. Compute mutable view bounds before
taking the exclusive borrow (e.g. `let n=len(items)`, then
`view(&mut items,0,n)`); accessing the exclusive root inside later bound
expressions remains rejected.

Run `rivet build examples/systems/explicit_lifetimes.rvt -o lifetimes`.
The sliding-window benchmark now also evaluates the explicit borrowed
container + secondary reference path; all variants must match the checksum.
No general lifetime inference, partial moves, disjoint splitting or
whole-compiler proof is implied.

## Alpha 34: statically disjoint projected loans

Native borrows may coexist when their paths are provably disjoint, including
different record fields and distinct nonnegative literal indices of an array,
buffer, vector or slice. Earlier shared or exclusive loans on the same root
are checked against every new projected path.

```rivet
struct Pair
    field left: [i64; 2]
    field right: [i64; 2]
end

fn update(a: &mut i64, b: &mut i64): i64
    a += 10
    b += 20
    return a + b
end

let pair = Pair([1, 2], [3, 4])
say update(&mut pair.left[0], &mut pair.right[0]) # 34
say update(&mut pair.left[0], &mut pair.left[1])  # 43
```

A same-place or ancestor/descendant loan conflicts when either loan is
exclusive. Dynamic indices that cannot prove disjointness are rejected.
Whole-root moves, resizing and direct writes remain conservatively blocked
while any projection is borrowed. Direct whole-root reads remain blocked
during an exclusive projected loan. Two ranges of the same underlying
container are still conservatively treated as overlapping; this is not
general runtime slice-range splitting.

Borrowed-return calls preserve the precise identity of the designated
source loan, not just a count of borrowed roots. Other disjoint paths become
available after invocation, while the returned slice's origin remains
protected until its lexical scope ends. Native array and vector bounds
checks remain unchanged and projected addresses are evaluated exactly once.
See [the executable example](../examples/systems/disjoint_borrows.rvt).

This is path-based static disjointness, not a general lifetime calculus or
permission to create arbitrary persistent references. Existing ownership,
move and runtime safety checks still apply.

## Alpha 35: explicit input-derived reference returns

A native function can return a shared or exclusive reference to a named
borrowed input, or a checked projection of that input. Non-slice reference
returns require an explicit `from input` relationship on the signature.

```rivet
struct Pair
    field left: i64
    field right: i64
end

fn left(p: &mut Pair): &mut i64 from p
    return &mut p.left
end

let p = Pair(20, 9)
if true
    let alias = left(&mut p)
    alias += 22
    say alias # 42
end
say p.left # 42
```

The caller's inferred lexical binding denotes the referent. Reading a scalar
alias copies its *value*, not the pointer. Assignment to a mutable alias updates
the original; assignment through a shared alias is rejected. Reborrowing a
reference binding or passing an explicit matching reference-returning call
into a native function works. References may derive from borrowed scalar,
record, array, vector, byte buffer or slice storage; normal projected index
bounds and ownership checks still apply.

Every return path must derive from the designated borrowed input. Returning
a local value's address, an unrelated input's address or escalating shared
borrowing to mutable is rejected, including through nested generic or
module-linked calls. Only the exact loan for the designated input survives
at the caller. Whole-root loans may conservatively protect more storage than
the final projection. References cannot be stored in records, collections,
first-class values or arbitrary persistent locations; bindings expire at
their lexical scope. Reference-valued contract results remain unsupported,
but ordinary preconditions and checked execution still apply.

See [the executable example](../examples/systems/reference_returns.rvt).
This adds native input-derived shared and mutable reference results, not
unrestricted lifetimes, lifetime inference or raw pointers.


## Alpha 41: checked mutable split views

A runtime-selected boundary can partition one mutable container or view into
two nonoverlapping lexical slices without copying:

```rivet
let items = [0, 0, 0, 0]
let midpoint = 2
if true
    let left, right = split_at(&mut items, midpoint)
    left[0] = 12
    right[0] = 30
    say left[0] + right[0]
end
say items[2]
```

The two-name binding is native-only and specifically requires
`split_at(&mut root, midpoint)`. It is not general tuple destructuring or
a first-class pair value. The parent must be mutable fixed-array, byte,
copyable-element Vec or mutable Slice storage, including an eligible
checked field/index projection. The compiler borrows that place exclusively
before evaluating the midpoint, computes the midpoint once, checks
`0 <= midpoint <= len(root)`, and constructs two descriptors for
`[0, midpoint)` and `[midpoint, length)`. Compute a midpoint depending
on the parent's length before the split; reading the parent while it is
exclusively borrowed is not allowed. Empty halves have null data and zero
length; indexing an empty half traps. No allocation or copying happens in
the split itself.

Each sibling is a distinct local loan root, so both can be mutated, passed
to two mutable slice parameters, or independently reborrowed. A sibling can
be split again while the other is still available. Access, move, resize or
overlapping reborrow of the original backing place remains prohibited until
the entire containing lexical block ends. Existing conservative
projected-place restrictions apply. Views cannot be assigned, copied,
packed into owning data, or returned. In this milestone, even a half
originating in a borrowed parameter or its subview cannot escape its
defining function via returned-reference syntax; broader lifetime
inference and arbitrary disjoint dynamic ranges remain unfinished.

Native tests exercise boundary and empty cases, nested splits, exact
one-time midpoint evaluation, both siblings used simultaneously,
module-linked generic functions, projected bytes, branch/loop exit
cleanup and compile-time rejection of conflicts and escapes. A deterministic
independent oracle checks all 325 partitions for lengths 0 through 24 at O3
and in the Linux UBSan/tracked heap configuration.

## Alpha 48: independently positioned mutable range pairs

[Checked range borrows](native-range-borrows.md) extend split_at to two independently chosen half-open intervals, checking both bounds and disjointness before creating the sibling views.
