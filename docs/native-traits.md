# Native static traits (Alpha 32–33)

Traits describe a reusable interface. A concrete type opts in through one
explicit implementation mapping each method to an ordinary typed native function.

```rivet
trait Measure
    fn measure(value: &Self): i64
end

struct Meter
    field number: i64
end

fn meter_measure(value: &Meter): i64 = value.number

impl Measure for Meter
    measure = meter_measure
end

fn twice[T: Measure](value: &T): i64
    return Measure.measure[T](&value) * 2
end

let value = Meter(21)
say twice[Meter](&value) # 42
```

A trait method is resolved to its ordinary implementation at compile time.
A call such as `Measure.measure[Meter](&value)` works without a generic
wrapper, and `T: Measure` rejects types without implementations. Traits may
also constrain generic data types. There are no dynamic values, virtual tables,
runtime dispatch checks or hidden allocations. The borrow, move, checked
arithmetic, effect and contract rules of the native compiler still apply to
the actual function and call.

## Interfaces across modules (Alpha 33)

Traits are ordinary named module declarations, exported through the existing
local import system. A separate file can implement an imported trait for an
imported or locally declared type. For example, in `implementation.rvt`:

```rivet
import "api.rvt" as api
import "data.rvt" as data

impl api.Measure for data.Meter
    measure = data.read
end
```

The file containing the trait can define generic functions constrained by it;
the calling file imports the trait declaration and implementation module:

```rivet
import "api.rvt" as api
import "data.rvt" as data
import "implementation.rvt" as implementations

fn twice_again[T: api.Measure](value: &T): i64
    return api.Measure.measure[T](&value) * 2
end

let m = data.Meter(21)
say api.twice[data.Meter](&m)
say twice_again[data.Meter](&m)
say api.Measure.measure[data.Meter](&m)
```

Explicit `from ... import ... as ...` aliases are also supported. The linker
resolves traits, types and functions to canonical module identities.
Two different modules may export the same trait name; two implementations
of the *same* trait and concrete type across linked files are rejected.
Importing a file more than once does not duplicate its implementations.
An implementation module must be explicitly included in the local import
graph; the compiler does not search packages or load code dynamically.
The normal source-lock workflow covers the implementation source.

Try the real project:

```sh
python -m rivet.project --root examples/systems/trait_project check
python -m rivet.project --root examples/systems/trait_project lock
python -m rivet.project --root examples/systems/trait_project build
```

The resulting native program prints 42, 42, 21. The compiler requires the
project's explicit local source list and a matching lock before building.

## Rules and boundaries

- Define traits, implementations, types and ordinary functions before the
  executable statements. Implementations must bind every method exactly
  once; duplicate implementations of the same trait and type are rejected.
- Trait signatures require at least one `Self`, `&Self` or `&mut Self`
  parameter. Other arguments and returns can be native scalars; a returned
  `Self` is allowed by value. Borrowed return types and arbitrary nested
  type expressions are not supported.
- Bind only ordinary fully typed native functions with exactly matching
  signatures after substitution, not generic or foreign declarations.
  Implementation bodies are compiled and checked even if unused.
- Implementation targets are named concrete scalar or nongeneric value
  types. No blanket/generic implementations, inheritance, associated types,
  dynamic trait objects, argument inference or method-call sugar yet.
  Projects use explicit local imports, canonical names and fully checked
  implementation signatures.
- Limits: 32 traits, 8 methods per trait, 16 parameters per method, and 128
  implementations. Existing specialization limits continue to apply.
- Trait bodies are signatures, not default implementations. Generic template
  bodies are checked when specialized, not proven valid for all types.

Run the native example:

```sh
python -m rivet native-check examples/systems/static_traits.rvt
python -m rivet build examples/systems/static_traits.rvt -o static-traits
./static-traits
```

Output: `42` and `18`. The compiler uses the same generated C11 for
an equivalent direct call and trait dispatch (with aligned source positions).
This is a compile-time abstraction, not a universal Rust performance claim.
