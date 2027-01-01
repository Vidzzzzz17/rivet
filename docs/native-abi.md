# Checked native libraries and optimization modes (alpha 13)

Rivet can build a platform-native shared library, usable from C-compatible
hosts without the Python interpreter or Rivet runtime. The original ABI covers the pure scalar subset; [Alpha 47 adds checked numerical slice exports](native-abi-spans.md). Arbitrary raw pointer operations remain unsupported.

## Short syntax

```rivet
fn square(x) = x*x
say square(12)
```

The named expression form is equivalent to a normal function with a single
return statement. No explicit `return` or `end` is needed. It works in the
interpreter, bytecode VM and native compiler; native code also supports
explicit types and generic functions:

```rivet
fn identity[T](x:T):T = x
fn triple(x:i64):i64 = x*3
```

Normal block functions retain contracts and multiple statements. The
expression form is deliberately not a syntax for attaching inline contracts.

## Build a native shared library

```rivet
fn square(x:i64):i64
    requires x>=0
    return x*x
end
```

```sh
python -m rivet build-lib examples/systems/checked_library.rvt --export square -o rivet_checked.so
python -m rivet abi-header examples/systems/checked_library.rvt --export square > rivet_checked.h
```

For Windows select `.dll`; for macOS use `.dylib`. Repeat `--export` for
each function to expose. The program must contain declarations only. Every compiled library function is checked for pure static calls without owned heap parameters/results, allocations, I/O, worker effects or arbitrary system calls. Numerical lexical slice parameters are supported by Alpha 47; general references and borrowed results remain excluded. Up to 64 distinct named exports and 16 scalar or slice arguments per export. C API output types are fixed-width integers and (Alpha 25) binary64 C `double`, with bool represented as
`uint8_t` (0 or 1). Non-finite f64 arguments return status 1; see [numerics](native-numerics.md). The emitted header is the source of truth.

```c
int32_t rivet_square(int64_t a0, int64_t *out);
```

Load the library using your platform's normal dynamic loader. Example
checked outcomes: 12 returns status 0 and output 144; negative input or
overflow returns status 2 and leaves the previous output intact; NULL output
or invalid boolean argument returns status 1. Status 3 means an active same-thread
ABI trap context. No exception crosses the C boundary. Function-level
contract and arithmetic failures are contained using thread-local checked
trap frames; a subsequent valid call still works. Independent host threads
have independent trap state. Calls may block forever if the source never
terminates. Invalid non-NULL pointers, platform stack exhaustion and hostile
hosts are outside this safety guarantee; only the caller can ensure its
output pointer is valid and writable. Public ABI stability is not yet promised.

## Optimization levels and measured benchmarks

```sh
python -m rivet build example.rvt --opt-level 3 -o example.native
python -m rivet.project --root myapp build --opt-level 3
python -m rivet build-lib examples/systems/checked_library.rvt --export square --opt-level 3 -o checked.so
python -m benchmarks.compute --iterations 10000000 --runs 7
```

Levels 0, 1, 2 (default), 3, and s are available. All retain checked
arithmetic, bounds, lifetime and contract semantics. `--intrinsic-checks`
opts into GCC/Clang checked-overflow instructions; the portable branch checks
remain the default, and the two modes are differential-tested. The best
option depends on target and workload, so do not assume an optimization flag
will always improve performance. Binary optimization flags are explicit
build inputs; the project source lock does not guarantee identical binaries.

The new checked recurrence benchmark compares Rivet portable O2, portable O3,
overflow intrinsics, C and optional Rust, requiring the exact verified result
before timing. Existing binary checksum benchmark remains separate. The CI
Ubuntu job compares both; numbers include process startup, and there are no
claims of general superiority. Local GCC 14.2, 10M iterations, seven samples:
O2 median 89.41 ms, O3 75.93 ms, C O2 77.56 ms; Rust absent locally but CI
requires installed Rust for the compute comparison. This run shows ~1.18x
O3 versus O2 on that recurrence, within-system measurement only. Timing
varied across prior runs, and intrinsic checks did not consistently beat the
portable mode. Keep measuring.

Alpha 30 adds the reverse direction: [explicit trusted scalar C imports](native-foreign.md) for standalone native programs. Alpha 39 adds [borrowed byte-span C imports](native-foreign-bytes.md). Export libraries remain free of foreign imports.
