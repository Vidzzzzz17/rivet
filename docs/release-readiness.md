# Systems language release readiness

Rivet remains an experimental alpha. The aim is a usable, independently
verified systems language, not a claim of parity based on a benchmark or
a list of implemented syntax. This audit distinguishes working subsystems
from release gates that are not yet satisfied.

| Area | Working evidence | Remaining gate |
| --- | --- | --- |
| Core native language | Real C11-to-native executables, static scalar types including checked finite f64 and 22 math operations, strings, arrays, functions, records, generic data with explicit scalar-family and static trait bounds, exhaustive matches, module-linked traits | f32, complex/decimal and broader numerics, dynamic traits, broader inference, specification consistency, wider standard library |
| Ownership | Explicit moves, borrowed slices, nested vectors, owned records, owned enum variants, typed cleanup on scope exits, checked statically disjoint projected loans, explicit single-source borrowed slice and lexical reference returns, checked dynamic two-way mutable splits and disjoint independently positioned range pairs, checked owned subvalue replacement and direct and nested static local-record partial ownership/restoration, loop-edge invariant checking for temporary extraction, checked ordered and constant-time swap removal from owned vectors | General independently selected multi-range loans, dynamic vector holes, general lifetime relationships and arbitrary escaping references, richer move joins and proof of alias safety |
| System ABI | Scalar and checked numeric slice C ABI exports, actual dynamic libraries and trusted standalone and locked local scalar/borrowed numeric span C imports | General pointer/structured ABI layouts and owned buffer exports, dynamic loading, external package-integrated foreign dependencies, general OS resource and handle lifetime guarantees |
| OS | Bounded recoverable file I/O, persistent move-only file, TCP client and listener handles, independently owned accepted connections and scoped listening servers, isolated thread pairs and scoped shared atomic i64 worker pairs, bounded ordered native parallel map and explicit synchronous hostname resolution and checked IPv4/IPv6 UDP exchange | persistent UDP endpoints, deadline-aware resolver, TLS, async, broader atomics/thread primitives, cancellation and process APIs |
| Compiler | Real native code through C11 and host optimizer, bounded bulk operations and benchmark harness | Optimizing language IR, broader coverage-guided fuzz testing, equivalent workload coverage with regression limits |
| Tools | CLI, formatter, locked project build, managed bytecode debugger and local VS Code preview | Project-aware completion, native debugger, broader IDE integrations, registry/resolution and supply-chain workflow |
| Verification | Runtime guards, advisory checker and independent affine integer proof certificates | Independently verified source lowering and ownership/loop reasoning; no unchecked removal of guards |
| Distribution | Unsigned versioned previews, cross-platform CI artifacts and reproducible wheel checks | Signed releases, verified installation on clean physical systems, reproducible native binaries and rollback |

## Direct checks

Alpha 25 implements checked finite binary64 arithmetic, explicit conversions,
scientific notation, typed containers and scalar C ABI exports to host code
(see [numerics](native-numerics.md)). Alpha 26 adds checked single-input slice returns, and Alpha 27 adds 22 checked native mathematical operations. Alpha 28 adds sequential bounded IPv4 listeners with checked native callbacks. Alpha 29 adds explicit single-input-origin slices for functions with multiple borrowed inputs, including directly borrowed containers and record projections. Alpha 30 adds trusted, explicit scalar C imports. Alpha 31 adds enforced built-in scalar-family constraints without runtime dispatch. Alpha 32 adds user-defined single-source static traits and exact implementation signatures. Alpha 33 adds trait declarations and implementations across explicit local modules with canonical identities. Alpha 34 adds disjoint field and literal-index projection loans; dynamic ranges and general references remain incomplete. Alpha 35 supports input-derived lexical reference returns. Alpha 36 adds move-only persistent native file handles with recoverable chunk operations and automatic close. Alpha 37 adds move-only persistent TCP connections with per-call deadlines and half-close. Alpha 38 adds persistent move-only TCP listeners and independent accepted connections. Alpha 39 adds explicit trusted borrowed byte-span C imports. Alpha 40 adds explicitly trusted locked local C inputs and headers. Alpha 41 adds dynamically checked disjoint mutable lexical split views. Alpha 42 adds explicit initialized owned field and vector-element replacement. Alpha 43 adds scoped shared atomic i64 worker pairs and checked atomic operations. General lifetime inference and arbitrary escaping references, dynamic traits, general pointer/structured FFI, async syntax and HTTP requests
remain unimplemented. Alpha 23 added owned nominal vectors and owned enum payloads. The CLI lists native build, scalar library
build, ABI header, type check, formatter, VM and interpreter support. The
project CLI supports init, check, status, lock, verify and build, not a package
registry. The language server advertises synchronization and document symbols. The managed VM has a local terminal debugger; native machine-code debugging is still unfinished. The 424-case seeded native corpus checks successful output, runtime traps and static safety rejections against an independent reference. The local VS Code preview includes a packaged extension with syntax highlighting, diagnostics and document symbols; actual desktop-host acceptance and full IDE/debugger support remain open.

## Performance checks

Local Linux GCC 14.2, five samples, fresh-process medians with equivalent
checksums, on Alpha 22/23 candidate before the typed nominal-vector change:

- 500,000 elements, 8 passes: checked Rivet scalar reduction 8.570 ms;
  bulk reduction 5.974 ms; C 8.415 ms. Sum 2,014,988,424.
- 1,000,000 vector elements: Rivet O2 7.500 ms; O3 9.264 ms;
  C 6.983 ms. Sum 499,999,500,000.

Rust was unavailable locally; CI has a Rust comparison harness. These
workloads do not establish that Rivet is generally faster than Rust or C.
A performance gate requires repeatable CPU, allocation, I/O, parallel
and compiler workloads with equivalent semantics and environment metadata.

## Release decision

No stable production-release claim until the [completion gates](completion-plan.md)
pass. A working native compiler and independently tested alpha are valuable,
but they are not proof of full systems-language parity. Prioritize remaining general lifetime/ownership checking, broader native numerics, ABI/OS features, tooling,
and reproducible signed distribution. Preserve all existing passing tests.
