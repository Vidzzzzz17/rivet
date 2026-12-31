# Rivet systems-language roadmap

**Goal:** preserve approachable Rivet syntax while building a dependable,
native, contract-oriented systems language. Performance or safety superiority
must be measured, not announced. The baseline is the existing v1.1
interpreter and bytecode VM.

| Stage | Scope | Acceptance gate |
| --- | --- | --- |
| Native foundation (experimental) | Checked i64/bool C11 backend, functions, control flow, runtime contracts | Native binary execution; differential tests; overflow and failed contracts trap |
| Static semantics | Explicit types, numeric widths, type inference, generics, enums, pattern matching | Written semantics; compile-fail tests; no implicit unsafe conversion |
| Memory and effects | Ownership, borrowing, lifetimes, slices, allocation and capability-aware I/O | Alias/use-after-free compile-fail tests, effect checks, documented unsafe boundary |
| Verification | Typed IR, explicit proof obligations, machine-checkable proof certificates, loop invariants | Independent checker; reject invalid certificates; preserve runtime checks unless justified |
| Native optimizer | SSA IR, optimization passes, debug info, fast incremental builds, portable targets | Differential and randomized tests; reproducible build/runtime benchmarks vs Rust and C |
| Ecosystem | Modules, package manifests, lockfiles, standard library, language server, debugger | Multi-module builds, reproducible packages, cross-platform fixtures |

The verifier for the dynamic VM is currently advisory; `PROVEN` is a
local static inference label, not a proof certificate. Cases involving
dynamic calls, aliases and captured state require deeper analysis.
The new native backend deliberately does not rely on those reports.

Reference points: [Rust language reference](https://doc.rust-lang.org/reference/)
and [Rattle research compiler](https://github.com/anthropics/rattle).
Rivet remains an independent implementation. Rattle's machine-checked
backend and ownership model are major future engineering work, not features
already delivered in Rivet.
