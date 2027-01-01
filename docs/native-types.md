# Native type and value semantics (1.2 alpha 26)

This document specifies the implemented native subset rather than promises
about a future full language. The Python-hosted VM and interpreter implement
the original dynamic language. Native type annotations are accepted by
`build`, `emit-c`, and `native-check` only.

## Types

| Form | Meaning | Representation |
| --- | --- | --- |
| `i64` | signed 64-bit integer | C int64_t |
| `u8` | unsigned 8-bit integer | C uint8_t |
| `i16`, `i32`, `u16`, `u32` | checked fixed-width integers | corresponding stdint C types |
| `str` | immutable static UTF-8 string | private static descriptor |
| Enum name | named tag, optional copyable or owned payload | C enum or tagged union |
| `f64` | finite binary64 floating point | C double |
| `bool` | true or false | C bool |
| `[T; N]` | fixed length value array, scalar T, 1 <= N <= 1024 | C struct containing an array |
| Record name | named fields with prior-defined value types | C struct |
| `&T`, `&mut T` | call-scoped shared or exclusive parameter | C pointer (const for shared) |
| `bytes` | sole-owner runtime-sized byte buffer; explicit move or borrow | private C allocation descriptor |

Integer literals have i64 type; finite decimal and scientific literals have f64 type; bool literals have bool type. See [native numerics](native-numerics.md) for rounding and checked explicit conversions. Byte values
require explicit checked conversion `u8(i64)`; `i64(u8)` widens. Operations
between unlike scalar types are rejected rather than coerced. Array literals
infer one homogeneous scalar element type and their exact length. Empty,
heterogeneous, nested and record-element arrays are rejected. Record fields
may contain scalars, fixed arrays or previously declared records. Records
contain 1..64 distinct fields and a conservative 16 KiB bound (8 bytes per
scalar slot). No recursive record layout is accepted.

## Variables and values

Every binding is initialized; `let x: T = expr` checks the declared type.
Without annotation the initializer determines the type. A later assignment
must have the same exact type. Names may not shadow other active bindings,
functions, records or reserved intrinsics. Bindings are lexical and local to
blocks or functions. Scalar, fixed-array and record parameters and returns are copied, unless explicitly borrowed. Owned heap buffers transfer rather than copy. In particular,
writing a field or element of a copied array or record cannot mutate its
original. No raw addresses, persistent pointers or explicit deallocation are exposed.
The `bytes` type supports explicit affine transfers via `move(owner)` and [automatically cleaned owned heap buffers](native-heap.md)
without exposing allocation pointers. Call-scoped references support shared and exclusive access under
[restricted borrowing rules](native-borrows.md); ordinary references cannot
escape their calls. [Input-derived slice returns](native-views.md#alpha-26-return-borrowed-subranges) preserve the caller loan. Stack exhaustion and toolchain defects are still possible;
this is not a complete ownership/lifetime checker.

Indices must be i64. Each generated index read or write checks
`0 <= index < length` before array access. Index assignment and compound
assignment check the selected place once, before evaluating the right-hand
side. Reads evaluate the target value and then the index. Record member names
are statically checked; field writes must target a local record or nested
record field. A record constructor takes every field in declaration order
and checks each argument's type.

## Evaluation and errors

Expressions evaluate left to right. `and` and `or` require booleans and
short-circuit. Equality accepts equal scalar types only; ordering accepts
two matching numeric types. Checked arithmetic traps rather than wrapping. Signed
remainder is floor remainder (sign of divisor); `idiv` truncates toward zero.
The i64 minimum divided by -1, zero divisors, a byte cast outside 0..255,
and byte shifts outside 0..7 produce runtime errors. Left shifts also trap
when the shifted result exceeds 255. Conditions must be bool. Native
`for i in start..end` evaluates endpoints once and ranges over increasing,
exclusive i64 values; assignment to the iteration binding does not change
the loop counter. Out-of-bounds and arithmetic failures exit nonzero and
include a source line. Earlier output is not rolled back.

## Contracts and effects

Require clauses run before the function body; ensure clauses run at the
single return epilogue. `old(parameter)` copies the entry parameter, including
array/record fields. Owned buffers do not support `old(buffer)` snapshots; contracts may read their contents and length. A failed condition exits nonzero. Pure intrinsics can
appear in contracts; user-defined calls and stdin/stdout effects cannot.
Runtime checks are never erased on the strength of advisory VM proof reports.
There is not yet a proof-certificate checker or formal semantics verified
against machine instructions.

Binary stream intrinsics operate on stdin/stdout; native OS intrinsics read command arguments and bounded binary files or exclusively create a new file. Bounded IPv4 client exchange exists; general network sockets, process APIs, raw pointers and arbitrary FFI imports do not. See [native OS capabilities](native-os.md). Errors abort. The compiler emits
C11 and relies on GCC/Clang and the platform runtime.
