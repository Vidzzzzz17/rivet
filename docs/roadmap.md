# Rivet systems-language roadmap

**Goal:** preserve approachable Rivet syntax while building a dependable,
native, contract-oriented systems language. Performance or safety superiority
must be measured, not announced. The baseline is the existing v1.1
interpreter and bytecode VM.

| Stage | Scope | Acceptance gate |
| --- | --- | --- |
| Native foundation (experimental) | Checked i64/bool C11 backend, functions, control flow, runtime contracts | Native binary execution; differential tests; overflow and failed contracts trap |
| Typed value memory (alpha 2) | i64/u8/bool, explicit signatures, fixed scalar arrays, named records, binary stream I/O, checked indexing/bit operations | Typed compile-fail tests, copied records and arrays, all-byte binary filter; written semantics |
| Rich static semantics (next) | Additional widths beyond i16/u16/i32/u32/i64/u8, dynamic owned string type and borrowed slice views, generic data types and constraints, nested destructuring and owned heap variants | Compile-fail tests, no implicit unsafe conversion |
| Call-scoped loans (alpha 3) | Shared/exclusive reference parameters, reborrowing; no escape or overlapping mutable loans | Real mutation, shared read, compile-fail alias and escape tests |
| Scoped owned heap memory (alpha 4) | Runtime-sized zeroed byte buffers, checked indexing, one local owner, lexical cleanup and borrow-only calls | Allocation/drop balance, nested break/continue/return and fault tests |
| Affine owned buffer transfers (alpha 5) | Explicit move, owned params/returns, conservative branch and loan checks | Compile-fail use-after-move, checked bounds, balanced allocation after calls/branches/loops |
| Native projects and file I/O (alpha 6) | Static bounded local imports, namespaces, argument bytes and exclusive binary file creation | Cross-file type/owner tests, cycle/path escape rejection, binary-copy/no-overwrite tests |
| Native enums and recoverable I/O (alpha 7) | Named enum values, exhaustive matches, recoverable bounded file copy and exit status | Cross-module enum dispatch, compile-fail variants, exact byte copy, boundary/errors, no overwrite and heap balance |
| Native generic functions (alpha 8) | Explicit named type arguments, bounded deduplicated specialization, concrete contract/ownership checks, module linking | Native executable using scalar/record/enum/borrow/owned types, rejected mismatches and leaked/moved buffers, specialization cap |
| Native UTF-8 and checked slices (alpha 9) | Immutable static strings with byte indexing and code-point-safe slicing, owned binary copies, exclusive bounded memory writes | Exact UTF-8 and NUL bytes, bounds/loan violations rejected, independent buffer copies, heap balance |
| Native runtime and tooling (alpha 10) | Concrete recursion/forward declarations, checked 16/32-bit integers, structured scalar thread pairs, resizable byte buffers, value payload enums, local project locks, stdio language server, bounded affine proof certificates, C/Rust benchmark harness | Exact CLI and OS lane results, recursive moves, numeric and UTF-8 guards, local snapshot and protocol tests, independent certificate rejection |
| Recoverable OS and network I/O (alpha 12) | Recoverable whole-file reads and exclusive writes, bounded native IPv4 TCP request/response, monotonic deadlines, explicit status outcomes, loan/effect checks | Byte-exact local tests, oversize/timeout/refusal statuses, failure preserves response buffer, no implicit network use |
| Native interop and simpler syntax (alpha 13 candidate) | Checked scalar C ABI library and header; thread-local contained traps; expression functions across all engines; opt-in compiler flags and measured compute benchmark | Real native C host validates library calls and failures, concurrent host thread test, differential arithmetic and native/VM/interpreter syntax tests |
| Generic value data types (alpha 14 candidate) | Nominal monomorphized generic records and tagged enums, nested type arguments, explicit constructor and exhaustive match syntax, native module namespaces | Real nested and cross-module executable tests, wrong specialization/redeclaration/recursive layout and conflicting loan rejection, layout/instantiation bounds |
| Growable owned vectors (alpha 15 candidate) | Native Vec[T] of copyable value types, geometric growth, explicit moves and scoped loans; no escaping element references | Native growth/pop and exact values, ownership/type rejection, checked bounds and capacity, sanitizer cleanup, C/Rust workload |
| Checked bulk native operations (alpha 16 candidate) | Range sums, fills and overlap-safe copies, proof-bounded narrow sums and narrow arithmetic lowering | Exact native and differential bounds/overflow tests, UBSan, checked scalar versus bulk benchmark |
| VM control-flow cleanup (alpha 17 candidate) | Structured loop jumps and nested finalizer completion stack; invalid loop exits rejected; RVTC v2 | Differential optimized/unoptimized VM and interpreter tests, serialized bytecode roundtrip, nested return/throw/break/continue ordering |
| Native binary64 numerics (alpha 25) | Finite f64 values, checked operations/conversion, typed containers, scientific literals, C ABI guards | Real executable and shared library, boundary and differential checks, checked C/Rust recurrence |
| Input-derived native slice returns (alpha 26) | Single-input shared or mutable borrowed slice returns, lexical caller loan propagation, generic/module specialization | Compile-fail local escapes and alias conflicts, native mutation, sanitizer and checked C/Rust sliding-window workload |
| Checked native math (alpha 27) | 22 typed binary64 functions, explicit domain and result checks, system libm, fused multiply-add | Differential and boundary tests, scalar C ABI recovery, checked C/Rust square-root recurrence |
| Native scoped TCP server (alpha 28) | Real IPv4 listener, sequential checked request/response callback, bounds and deadline, typed recoverable outcomes | Binary and empty loopback requests, native client interoperability, rejection, bind collision, timeout, sanitizers |
| Explicit borrowed-result source (alpha 29) | `from input` relationship in native multi-input functions; borrow directly from caller containers and records; unrelated call loans release at return | Provenance and alias compile-fail tests, projected native mutation, exact descriptor and sanitizer/benchmark checks |
| Persistent TCP listeners (alpha 38) | Move-only ListenerHandle with numerical bind/listen, ephemeral ports, bounded accept into independent SocketHandle | IPv4/IPv6 two-connection loopback, timeout, bind collision, move and cleanup checks |
| Persistent TCP resources (alpha 37) | Move-only native SocketHandle with checked connect/send/read/write shutdown/close, per-call deadlines | Real IPv4/IPv6 multi-chunk streaming, timeout and EOF, ownership/effect checks and resource tracking |
| Persistent file resources (alpha 36) | Move-only native FileHandle, checked open/read/write/flush/close, automatic scope cleanup | Real chunked copy, move/alias/effect rejection, exclusive create, EOF/status and resource tracking |
| Managed debugger and native property corpus (alpha 35) | Local VM source/opcode breakpoints and read-only inspection; seeded input/output/trap/alias checks against an independent oracle | Real source and RVTC debug CLI, generated O0/O3 native corpus; not native machine-code debugging |
| Native reference returns (alpha 35) | Explicit from-input shared/mutable reference results with inferred lexical aliases, projected and nested generic returns | Native mutation and module/recursive return tests, compile-fail local/unrelated origin and mutability escapes, sanitizer |
| Native IPv6 TCP (alpha 34) | Strict numeric IPv6 client and listener, bounded existing status/deadline semantics, IPv6-only listener | Real IPv6 loopback, malformed-literal rejection, timeout and heap/sanitizer checks |
| Statically disjoint projected loans (alpha 34) | Separate known record fields and literal indexes, conservative dynamic conflicts, exact retained source loan identity | Native and sanitized disjoint mutation, direct overlap and move/resize rejection, retained sibling reuse |
| Module-linked traits (alpha 33) | Qualified trait bounds and implementation mapping across explicit project modules, canonical conformance | Real native project and lock workflow, alias/collision/duplicate/missing implementation checks |
| User-defined static traits (alpha 32) | Explicit Self signatures, exact implementations on concrete types and static trait constraints/dispatch | Positive and compile-fail conformance, alias checks, native execution, equivalent generated C |
| Native type-family bounds (alpha 31) | Explicit Signed, Unsigned, Integer, Number and Scalar bounds for functions and nominal generic data; monomorphized concrete checks | Compile-fail family mismatches, nested/imported specialization tests, identical generated C for bounded and equivalent unbounded instances |
| Scoped shared atomic workers (alpha 43) | Standalone AtomicI64 and joined worker pair, sequentially consistent operations and checked arithmetic | Real contention, one-winner compare-exchange, overflow, ownership/effect rejection, UBSan and heap balance |
| Checked owned subvalue replacement (alpha 42) | Exclusive projected owner exchange, initialized replacement, return prior owner, preserve parent | Native records, vectors and nested enum/record cleanup, exact index ordering, conflicts and UBSan |
| Checked dynamic mutable split views (alpha 41) | One runtime-validated midpoint yields disjoint mutable lexical siblings, zero-copy, nested splits | Native mutation, independent 325-partition oracle, bounds/empty tests, alias/escape rejection and UBSan |
| Locked local C projects (alpha 40) | Manifest-pinned local C sources/objects and headers, snapshot-only listed inputs, explicit build trust | Native CLI build, header/object tampering, changed-original snapshot, missing opt-in and path rejection |
| Trusted borrowed byte C imports (alpha 39) | Explicit shared/exclusive bytes and u8 slices, pointer+length ABI, exact bounds and loan checks | Real source adapter at O0–O3/Os, zero-length ABI, module/generic calls, typed rejection and UBSan |
| Trusted scalar C imports (alpha 30) | Explicit native declarations, by-value scalar C adapter ABI, checked boolean/f64 outputs, opt-in local linking and foreign effect restrictions | Native source/object tests, multiple adapters, modules and generics, compile-fail and sanitizer checks |
| Memory and effects | General lifetimes, borrowed slices, general threads/atomics/async, FFI and richer capability-aware I/O | Alias/use-after-free compile-fail tests, effect checks, documented unsafe boundary |
| Verification | Verified source-to-IR lowering, richer proof obligations, memory/concurrency proofs, loop invariants and verified backend | Independent checker; reject invalid certificates; preserve runtime checks unless justified |
| Native optimizer | SSA IR, optimization passes, debug info, fast incremental builds, portable targets | Differential and randomized tests; reproducible build/runtime benchmarks vs Rust and C |
| Ecosystem | Registry resolver, larger native standard library, packaged IDE extension, project-wide language analysis, debugger and signed releases | Multi-module builds, reproducible packages, cross-platform fixtures |

The verifier for the dynamic VM is currently advisory; `PROVEN` is a
local static inference label, not a proof certificate. Cases involving
dynamic calls, aliases and captured state require deeper analysis.
The new native backend deliberately does not rely on those reports.

Reference points: [Rust language reference](https://doc.rust-lang.org/reference/)
and [Rattle research compiler](https://github.com/anthropics/rattle).
Rivet remains an independent implementation. Rattle's machine-checked
backend and ownership model are major future engineering work, not features
already delivered in Rivet.
