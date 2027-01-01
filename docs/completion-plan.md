# Rivet: one project, completed by evidence

The priority is an independently usable systems language. Do not call a
preview production-ready because a compiler produces one binary. Every
milestone must be exercised from the public command-line entry point on
Windows, Linux and macOS; local-only results are clearly marked.

## Gates

| Gate | Target | Evidence |
| --- | --- | --- |
| Language core | Concise expression functions, predictable types, records, enums, generics, modules and complete diagnostics; preserve existing code | grammar/spec, positive and negative syntax suites, VM/native differential tests |
| Memory and ownership | Generalized lifetime checking, generic owned data, slices, alias/escape checks and bounded cleanup | compile-fail suites, concrete ownership/cleanup tests, sanitizers, fuzzing |
| Native system ABI | C-compatible library exports and explicitly unsafe, audited foreign imports; structs/strings/buffers at ABI boundaries | Real C host, cross-platform linking, ABI layout tests, host-contained checked failures |
| OS runtime | Recoverable filesystem handles, network client/server, DNS/IPv6/TLS, async and cancellation, process capabilities | exact loopback tests, malformed input and deadline tests, documented effect controls |
| Speed | Multiple reproducible CPU, allocation, I/O, parallel and compiler workloads, baseline vs comparable C/Rust implementations | same output, same checked semantics, distributions with environment metadata and regression gates |
| Tooling | Offline projects, formatter, robust LSP, debugger, project diagnostics, dependency resolution with verified artifact integrity | clean-machine install/build, multi-module projects, editor/debugger integration, dependency security gates |
| Verification | Richer proof obligations, loop/ownership reasoning, independently checked certificates and clear runtime checks | invalid certificate rejection, source-to-IR coverage, no unsound removal of checks |
| Distribution | Versioned release, reproducible packages, signed native artifacts, rollback and cross-platform documentation | clean-machine installation, checksum/signature verification, published release notes and regressions |

Current builds are experimental alpha releases. Alpha 12 adds actual bounded
TCP and recoverable file I/O; Alpha 13 develops checked scalar ABI exports,
expression functions and explicit, measured optimization modes. Alpha 14 adds nominal, compile-time-specialized generic value records and enums, including nesting and module namespaces. Alpha 15 adds uniquely owned growable vectors of copyable native types, checked borrowing and geometric allocation. Alpha 16 adds checked zero-copy range reductions, fills and range copies, and safe narrowed arithmetic lowering. Alpha 17 repairs the VM's nested cleanup, loop exits and return/exception completion handling; old compiled bytecode requires recompilation. Alpha 18 addresses the six confirmed managed-runtime and checker audit defects; see [reliability boundaries](managed-reliability.md). Alpha 19 introduces [lexical, zero-copy borrowed views](native-views.md) with block-scoped shared/exclusive loans; Alpha 20 adds typed slice parameters, call-scoped views, and nested reborrowing across native generic and module-linked functions. Alpha 21 adds nested native owned vectors, explicit child transfers and recursive destruction, retaining the copyable-element fast paths. Alpha 22 introduces move-only records with owned fields, recursive destruction, concrete generic records, direct checked field reads/writes and consuming field extraction. Alpha 23 adds move-only enum payloads with consuming exhaustive matches and typed recursive destruction of vectors containing owned nominal values. Alpha 24 adds checked field/index projection loans, including nested owned containers and lexical projected views; the entire root remains loaned. Alpha 25 adds [checked finite native f64 numerics](native-numerics.md), explicit conversions, scientific literals and scalar ABI support. Alpha 26 adds [input-derived slice returns](native-views.md#alpha-26-return-borrowed-subranges) with caller-side lexical loans. Alpha 27 adds 22 [checked native math operations](native-numerics.md#alpha-27-native-mathematical-operations), including stable Euclidean length and explicit fused multiply-add. Alpha 28 adds [bounded native listening sockets](native-io.md#alpha-28-scoped-tcp-listeners) with checked sequential handlers and recoverable outcomes. Partial moves, disjoint projection splitting, general reference lifetimes, and generalized lifetime inference remain open. See the [release readiness audit](release-readiness.md). Remaining
features are not claimed as working until they meet their gates. No benchmark
of a single workload establishes general superiority to Rust, C or Rattle.
