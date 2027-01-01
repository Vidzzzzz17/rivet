# Native generic value data types (alpha 14)

Rivet can specialize both functions and immutable-layout, nominal value
records and tagged enum values ahead of time. No runtime reflection,
boxing, dynamic dispatch, or implicit conversions are introduced.

```rivet
struct Box[T]
field value:T
end

enum Option[T]
Some(T)
None
end

fn make[T](value:T):Box[T] = Box[T](value)

let box=make[i64](42)
let optional=Option[Box[i64]].Some(box)
match optional
case Option[Box[i64]].Some(value)
    say value.value
case Option[Box[i64]].None
    say 0
end
```

Output: `42`. Every specialization has its own distinct nominal type.
`Box[i64]` and `Box[bool]` are not implicitly interchangeable even when the
same template is used. The compiler generates one concrete checked layout
per distinct type-argument combination; nested templates form dependency
ordered C declarations. An exhaustive match must cover every variant of
the actual specialization.

## Value semantics and borrowing

```rivet
fn set[T](box:&mut Box[T], value:T):T
    box.value=value
    return box.value
end

let original=Box[i64](7)
let copied=original
say set[i64](&mut original,10)
say copied.value
```

Output: `10`, then `7`. Copies of copyable generic records/enums are independent
value copies. Shared references cannot mutate, and exclusive references
still cannot overlap an active shared loan. Alpha 22 permits named owned types such as bytes as generic record arguments: a record containing ownership becomes move-only, with recursive cleanup. See [owned records](native-owned-records.md). Alpha 23 also supports owned generic enum payloads with consuming matches. Reference type arguments remain rejected. A field may have a fixed scalar array
type such as `[T;3]` when T is a supported scalar.

## Modules and bounds

Data declarations may be imported using the existing explicitly rooted
local module linker. Generic type annotation and constructor names support
module namespaces, aliases, nested concrete type applications and generic
function substitutions. Native data type arguments are explicit; the
compiler does not infer them from constructor arguments yet.

- 1–4 distinct type parameters, 128 concrete data specializations separately
  from the 128 generic function specialization cap, bounded nesting.
- Native types are defined before use; self-referential and forward
  generic layouts rejected. This is not a recursive linked structure or
  arbitrary heap allocator.
- Existing 16 KiB conservative value layout cap, array length and scalar
  checks, exhaustive matching, compile-time ownership and contract rules
  remain active.
- Native-only feature; dynamic VM/interpreter do not gain generic data
  types or runtime dynamic type application.
- No trait constraints, inference, generalized
  lifetimes or unsafe interop claim.

```sh
python -m rivet native-check examples/systems/data_generics.rvt
python -m rivet build examples/systems/data_generics.rvt -o data_generics
./data_generics
```

The formatter recognizes native enum declarations and match/case nesting, including generic data types.

Windows: choose `data_generics.exe`. Expected output is 7, 42, 42, true,
255 (one per line). All generated programs use the existing checked C11
native pipeline; no extra runtime or packages.
