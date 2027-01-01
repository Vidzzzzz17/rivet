# Native generics and compile-time type families

Rivet's native compiler supports compile-time specialization of generic
functions, records and enums. An explicit list of 1–4 named type parameters follows the declaration name. Every parameter and the return value require an annotation.

```rivet
fn identity[T](value:T):T
    return value
end

say identity[i64](42)
say identity[bool](true)
say identity[u8](u8(255))
```

The compiler emits one concrete C11 function per unique tuple of generic
function and type arguments. Repeated calls reuse that specialization.
There is no dynamic dispatch, type erasure, or interpreter at runtime.

## Multiple types and fixed arrays

```rivet
fn select[T,U](key:U,expected:U,left:T,right:T):T
    if key == expected
        return left
    end
    return right
end

fn sum_pair[T](pair:[T;2]):T
    return pair[0]+pair[1]
end

say select[i64,bool](true,true,7,9)
say sum_pair[i64]([5,6])
```

The explicit type arguments can name i64, i16, i32, u8, u16, u32, f64, bool, bytes, str, a declared enum,
or a declared record, including one imported from a native module. A fixed
array annotation such as `[T;2]` is valid when T specializes to a supported
scalar. Generic calls can pass type parameters to earlier generic functions.
The same function may work for multiple types, but an unsupported operation
is rejected when the concrete instance is checked. For example, arithmetic
on bool or copying an owned bytes value is rejected.

## Type-family bounds (Alpha 31)

A declaration can require a concrete type family, for example:

```rivet
fn double[T: Number](x: T): T = x + x

struct Reading[T: Number]
    field value: T
end

enum Maybe[T: Scalar]
    Some(T)
    Absent
end

say double[i64](21)
say double[f64](2.5)
# double[bool](true) is a compile-time error.
```

| Bound | Permitted types |
| --- | --- |
| `Signed` | `i16`, `i32`, `i64` |
| `Unsigned` | `u8`, `u16`, `u32` |
| `Integer` | All six integer types |
| `Number` | All integer types plus `f64` |
| `Scalar` | Numbers plus `bool` |

Bounds are contextual names, not runtime types, and can be mixed with
unbounded parameters: `fn choose[A: Integer, B](a:A,b:B):B = b`.
All actual type arguments are checked before specialization, including
indirect calls, nested generic types and imported declarations. Unknown
bounds fail even if a template is unused. Bound checks add no generated
runtime dispatch or type tags. They do not waive ordinary ownership,
borrow, arithmetic or contract checks: a concrete scalar specialization may
still be invalid (for example, arithmetic on `bool`).

The built-in families are separate from [user-defined static traits](native-traits.md). No implicit
conversion or type inference is introduced. Generic bodies are still checked
at concrete instantiation rather than proven sound for every possible member.

## Ownership and borrowing

```rivet
fn replace[T](target:&mut T,value:T):T
    target=value
    return target
end

fn transfer[T](owner:T):T
    return move(owner)
end

let x=1
say replace[i64](&mut x,9)
let original=buffer(3)
let moved=transfer[bytes](move(original))
say len(moved)
```

The normal native borrow, move, scope cleanup and contract rules are applied
to each concrete specialization, without weakening checks. The second
example is meaningful only for the owned bytes type. Attempting to access
original after the transfer is rejected.

## Modules and limits

Declare generic functions before their uses. Both namespace and explicit
symbol imports work, for example `utils.identity[types.Header](value)`.
Generics can invoke earlier generic or ordinary functions. Ordinary functions
support forward and recursive calls; generic forward calls and recursive
specialization remain unsupported. The compiler bounds specialization to 128
distinct concrete instances, 24 nested instantiations, and a 250,000-visit
AST expansion budget. Names must not shadow existing declared types or
symbols. The ordinary native compiler performs all concrete type checks and
emits ordinary checked C11.

Dynamic trait objects, cross-module trait declarations, inferred type arguments, lifetime parameters, type-level
arithmetic, or arbitrary type expressions as type arguments. Signature
annotations are validated at declaration; unused template bodies are not
fully type checked until instantiated. The legacy VM/interpreter syntax
and behavior remain unchanged. Successful type checking is not a formal proof
of generated C or machine code.

```sh
python -m rivet native-check examples/systems/generics.rvt
python -m rivet build examples/systems/generics.rvt -o generic-demo
./generic-demo
```

On Windows choose a fresh `-o generic-demo.exe` and run
`.\generic-demo.exe`. Python and a GCC-compatible compiler are required for
building, not for execution.
