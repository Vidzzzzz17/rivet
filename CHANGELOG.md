# Changelog

Rivet is an experimental development preview. This is a condensed record of verified native milestones; for exact changes use [commit history](https://github.com/Vidzzzzz17/rivet/commits/main/), [CI runs](https://github.com/Vidzzzzz17/rivet/actions/workflows/ci.yml) and [completion plan](docs/completion-plan.md).

## 1.2.0a72 (development preview)

- Owned native child process handles with separate start, poll, bounded wait, terminate and deterministic direct-child cleanup.

## 1.2.0a71

- Scoped native channel groups of up to eight joined workers with deterministic result ordering and real multi-producer/multi-consumer FIFO contention.

## 1.2.0a70

- Native bounded i64 FIFO channels, scoped joined workers, recoverable send/receive timeouts and close/drain semantics, synchronized queue state and unique ownership.

## 1.2.0a69

- Bounded native direct child process execution with explicit argument vector, timeout and recoverable outcomes; no implicit shell or unrelated handle inheritance.

## 1.2.0a68

- Checked native ASCII integer parsing and formatting across bases 2–36, with signed extrema, explicit parse statuses, and no partial writes on failure.

## 1.2.0a67

- Checked native Unicode scalar encoding directly into borrowed byte destinations, with width calculation and no partial writes on failure.

## 1.2.0a66

- Strict native UTF-8 validation, scalar counting and recoverable byte-offset decoding using one checked decoder; works with borrowed byte spans, preserves outputs on error and retains previous UTF-8 validation.

## 1.2.0a65

- Native borrowed-byte equality, unsigned ordering, prefix/suffix and bounded linear substring search; no source copies, explicit offset semantics and independently checked binary results.

## 1.2.0a64

- Native binary field codecs now support signed i64 and finite f64 in both byte orders. Safe two's-complement decoding, binary64 representation checks, rejection of nonfinite wire payloads before reinterpretation, and exact negative-zero/subnormal roundtrips. Independent byte oracles, trap containment, and installed binary-file acceptance.

## 1.2.0a63

- Eight native binary field primitives for u16/u32, little- and big-endian, over checked byte buffers and borrowed byte spans. No allocation, unaligned typed access or host-endian dependency; bounds are checked before any store. Known-byte and randomized independent byte oracles, trap containment fixture and installed binary file roundtrip.

## 1.2.0a62

- Bounded native operating-system random bytes: Windows BCryptGenRandom (system-preferred), Linux/macOS getentropy. Checked length and recoverable source failures, no predictable fallback, transactional output and existing borrow/effect constraints. Actual native bytes, injected partial-failure cleanup and installed compiler acceptance.

## 1.2.0a61

- Persistent native read handles support checked absolute 64-bit seeks and logical position queries with a separate recoverable status. Successful seek clears EOF; negative offsets, closed handles, write-mode streams and I/O errors are explicit. Actual random-access, sparse-file, ownership and installed-compiler fixtures cover the new API.

## 1.2.0a60

- Native Windows argument users receive wide CRT argv and convert each requested argument to strict UTF-8, preserving CRT boundaries and empty arguments without code-page fallback. POSIX retains raw bytes. The native build selects the wide entry point for supported Windows compiler targets; actual argument-byte fixtures and installed/shipped Unicode file-copy CLI checks cover quoting, zero arguments, malformed UTF-16 and exclusive output creation.

## 1.2.0a59

- Shared bounded native path handling for directory listing, metadata, trapping and recoverable reads, exclusive writes/copies, and persistent file handles. Windows strictly converts UTF-8 to UTF-16; POSIX preserves all non-NUL bytes. Actual list-to-read and copy fixtures cover Unicode, raw POSIX bytes where supported, malformed Windows input, embedded NUL, size bounds and preservation of existing files.

## 1.2.0a58

- Bounded native nonrecursive directory listing with `dir_list(&path,&mut output,limit)`, typed recoverable status, unambiguous NUL-terminated basenames, native POSIX bytes / strict Windows UTF-8 conversion, and transactionally preserved output on failure. Independent filesystem fixtures, checked loans and effect restrictions, repeated failure/heap checks and installed compiler acceptance.

## 1.2.0a57

- Native read-only `path_info(&path,&mut size)` with typed file, directory, other, missing and recoverable error statuses. Checked 64-bit logical sizes, unchanged output except for regular files, no contents opened, POSIX and Windows metadata, effect guards, sparse-file and sanitizer tests, and installed compiler acceptance.

## 1.2.0a56

- Bounded process environment lookup with `EnvStatus`, explicit name/output borrows, checked limits and commit-on-success semantics. Native POSIX bytes and Windows UTF-8 conversion, empty/missing distinction, effect guards, six focused tests and installed compiler fixture. No mutation or enumeration.

## 1.2.0a55

- Native monotonic and Unix wall-clock milliseconds with checked timestamp conversion; bounded synchronous `sleep_ms(duration)` uses the same monotonic clock as socket deadlines, rechecks on wake/interruption, and returns measured elapsed milliseconds. Windows and POSIX implementations, effect guards, independent host-clock checks, POSIX signal-interruption/overflow tests, native UBSan and clean installed compiler acceptance. No async or real-time scheduling claim.

## 1.2.0a54

- Checked indexed insertion with `insert_at(&mut vector, index, item)`: supports empty, front, middle and end positions; evaluates arguments once under an exclusive loan, checks bounds before evaluating the item, reserves storage before shifting initialized values, then updates length after installing the item. Preserves order with copyable and uniquely owned elements, including nested owners and projected generic vectors. Mixed 300-operation list oracle, heap/UBSan and effect guards.

## 1.2.0a53

- Checked indexed removal from native vectors: `remove_at(&mut vector, index)` preserves order by relocating the suffix; `swap_remove(&mut vector, index)` relocates the last element in constant time. Both return the selected unique owner or copyable value, bounds-check before extraction, retain capacity and leave a fully initialized contiguous vector. Nested owners, owned enums, scalar/generic/projected vectors, borrow/contract/effect guards, heap/UBSan and a 240-operation independent list oracle.

## 1.2.0a52

- Scoped temporary partial ownership across native for/while loops: outer-record member extraction is allowed when every backedge, break, continue and while-condition exit preserves the conservative entry state. Nested loops, branch restoration, existing missing paths and recursive destruction tested; whole outer-owner moves and loop-carried ownership state changes remain rejected.

## 1.2.0a51

- Nested static partial ownership paths: `take_member(&mut packet.inner.body)` moves the selected child without consuming initialized siblings. Ancestor/descendant overlap rejection across control-flow joins; restoring an ancestor safely drops the still-live portion and clears all covered missing paths. 125 independent nested overlap oracle cases, recursive cleanup and sanitizer tests. Dynamic vector holes and generalized lifetime inference remain unsupported.

## 1.2.0a50

- Checked direct-record partial ownership: `take_member(&mut local.field)` transfers one owned field without consuming intact siblings; `restore_member` safely reinitializes moved or possibly moved fields. Conservative branch and exhaustive-match joins, whole-record and moved-path rejection, local loop scopes, generic/module-linked records and runtime cleanup. Includes independent 343-sequence and 64-branch static oracle cases and native sanitizer tests. Nested partial paths, dynamic vector holes and unrestricted lifetimes remain outside this milestone.

## 1.2.0a49

- Native checked numeric IPv4/IPv6 UDP exchange: one bounded datagram request and one matching-peer reply, a shared monotonic I/O deadline, recoverable oversize/timeout errors and unchanged output on failure. Empty datagrams are valid; peer selection is not cryptographic authentication. Real IPv4/IPv6 loopback, wrong-peer filtering, sanitizers and packaged CLI.

## 1.2.0a48

- Checked independently positioned two-range mutable borrows: `let first,second=borrow_ranges(&mut root,a,b,c,d)`. Each endpoint evaluates exactly once; both half-open ranges are checked against initialized length and nonempty overlap traps before either sibling is created. Reversed/gapped/empty intervals, nested disjoint reborrows, scope cleanup, generic projected storage, native shared-library trap and independent set-based exhaustive oracle tests.

## 1.2.0a47

- Checked native shared-library exports accept shared/exclusive numerical slices as host pointer/element count. Validate count, alignment, NULL, address overflow, exclusive-range and scalar-result overlap, and finite f64 input before reading or writing. Library retains scalar status/out ABI and thread-local trap containment; mutable span writes before a trap are not rolled back. Allocation/OS effects, arbitrary references and escaping/owned results remain excluded. Real dynamic host, concurrent calls, generated C header/UBSan and packaged shared library.

## 1.2.0a46

- Trusted C adapters accept shared/exclusive numeric vectors and lexical numeric slices as zero-copy typed pointer/element-count pairs. Supports u8, i16/u16, i32/u32, i64 and f64; initialized lengths, 16 MiB byte limit, empty NULL spans and live loans. Every mutable foreign f64 element is validated for finiteness immediately after the single invocation, before observing the result. Real signed/unsigned limits, disjoint slices, module/generic wrappers, all optimization modes and UBSan tests.

## 1.2.0a45

- Explicit synchronous native hostname resolution using the OS resolver. Validate ASCII DNS host labels and requested IPv4/IPv6 family before lookup, return one compatible numeric address with recoverable status and preserve output on failure. Bounded candidate scan, scoped/mapped IPv6 filtering, real localhost resolution and linked TCP connection, static effect/loan restrictions. Resolution itself has no deadline guarantee.

## 1.2.0a44

- Bounded ordered native `parallel_map` over shared i64 vectors and slices, with 1–8 real joined OS worker lanes, independent output allocation, static transitive effect checking and input loans that survive argument evaluation. Randomized serial oracle, empty/small partitions, module callbacks, checked runtime failures, heap/UBSan and a native eight-thread barrier test.

## 1.2.0a43

- Native standalone AtomicI64 owner, sequentially consistent atomic read/exchange/compare-exchange and overflow-checked fetch-add. Scoped atomic_pair runs two native workers sharing only an explicitly borrowed atomic cell, with joined lifetime and checked static effects; real contention, 100 compare-exchange races, recursive helper/ownership and sanitizer tests. No arbitrary shared mutable references or detached threads.

## 1.2.0a42

- Checked owned subvalue replacement via `replace_owned(&mut record.field,new_owner)` or checked vector element projection. Returns the previous unique owner and fills the slot with an initialized new owner; preserves siblings, vector length/capacity and enclosing ownership. Nested values and disjoint replacements, checked evaluation order, alias/escape rejection, recursive drop/UBSan tests.

## 1.2.0a41

- Checked dynamic disjoint mutable slices: `let left,right=split_at(&mut root,midpoint)` validates one dynamic boundary and produces two zero-copy sibling views. Nested splits, independent reborrows, fixed arrays, bytes, copyable vectors and projected storage; parent stays borrowed until lexical block exit. No slice escape or pair storage. Real native and Linux UBSan, independent 325-case partition oracle and lexical ownership rejection tests.

## 1.2.0a40

- Locked native projects can explicitly enumerate trusted local C adapter source/object files and headers. Exact SHA-256 pinning, private snapshots, checked portable paths, bounded metadata, explicit build-only --allow-c consent and no partial output. Real module-compatible C byte-adapter project and mutation/tampering regressions; original pure Rivet manifest/lock layout retained.

## 1.2.0a39

- Explicit trusted C imports accept shared/exclusive byte-buffer and u8-slice borrows. Each flattens to a bounded pointer plus exact initialized length, with empty spans represented as NULL and zero. Existing static loan/effect and return guards retained. Actual C source integration, module/generic/projected/named-view tests, sanitizer checks and a packaged example.

## 1.2.0a38

- Native move-only persistent ListenerHandle, strict numeric IPv4/IPv6 bind/listen, optional OS-assigned port, bounded accept into independently owned SocketHandle, bind collision rejection, recoverable statuses and automatic cleanup. Live two-connection loopback with close-independent accepted ownership and scoped cleanup checks.

## 1.2.0a37

- Native move-only persistent TCP client sockets with strict IPv4/IPv6 literals, bounded per-call connect/send/read deadlines, explicit write half-close, EOF, recoverable statuses and automatic scope cleanup. Real native loopback tests, handle/heap tracking, and a streaming example. DNS, TLS and persistent listeners remain unimplemented.

## 1.2.0a36

- Native move-only persistent FileHandle resources with checked open/read/write/flush/close, bounded binary chunks, exclusive destination creation, recoverable statuses and automatic scope cleanup. Native stream-copy example and leak instrumentation.

## 1.2.0a35

- Real managed bytecode debugger for source and RVTC, with source and opcode stepping, line breakpoints, bounded read-only locals and explicit abort. Native debugger remains future work.
- Seeded 424-case native differential/property corpus independently checks exact successful outputs, expected traps, and compile-time safety rejections across O0 and O3.
- Native input-derived shared and mutable reference returns with explicit source relationship and inferred lexical alias bindings. Checked projections, nested/generic/imported returns, precise retained loan identity; local/unrelated escapes, unsafe mutable escalation and stored reference values rejected.

## 1.2.0a34

- Installable local VS Code preview with syntax highlighting, real language-server diagnostics and document symbols; checked VSIX package and Node/Python integration tests.
- Native TCP clients and listeners accept strict numeric IPv6 literals, with existing bounded transfer, timeout and recoverable status semantics. IPv6 listeners are explicitly v6-only; mapped IPv4, scope IDs, DNS and TLS are not included.
- Native projected loans recognize statically disjoint fields and literal indices; returned slice calls retain the exact source loan and release unrelated paths. Conservative dynamic overlap, whole-root ownership and bounds checks retained.

## 1.2.0a33

- Native module-linked traits and implementations with qualified names, aliases, canonical identity and project-wide duplicate rejection. Native linked examples and locked project build validate static dispatch.

## 1.2.0a32

- Native single-source traits with explicit method signatures, checked concrete implementations, generic trait bounds and monomorphized static method calls. Ordinary borrow, contract and effect checks remain active.

## 1.2.0a31

- Explicit compile-time type-family bounds for native generic functions, records and enums, checked before each specialization and nested application. Existing checked native semantics and monomorphized code are preserved.

## 1.2.0a30

- Native trusted scalar C adapter declarations and explicit `--link-c` local C/object linking. Strict scalar signatures, checked boolean and finite f64 results, foreign effect restrictions and real cross-language tests. This is not general pointer-based FFI or a sandbox.

## 1.2.0a29

- Explicit native `from input` relationships for multi-input borrowed slice returns, direct borrowed container/record origins, and release of unrelated loans after invocation. Zero-copy returned descriptors, checked provenance and conservative whole-root borrowing retained.
- Repository documentation, Apache-2.0 license and attribution, contribution and security policy, issue/PR templates, package metadata and dependency/security analysis configuration.

## 1.2.0a28

- Scoped, sequential native IPv4 TCP listener with bounded request/reply buffers, typed status and monotonic I/O deadlines. Trusted handlers are not CPU-preempted; no HTTP, TLS or general socket handles.
- Alpha 28 verified on Windows, macOS and Linux: [324 tests per platform](https://github.com/Vidzzzzz17/rivet/actions/runs/53124288956).

## 1.2.0a27

- 22 checked finite binary64 native mathematical operations, domain/overflow checks, explicit fused multiply-add and portable system math library.
- [314 tests per platform](https://github.com/Vidzzzzz17/rivet/actions/runs/53121546941).

## 1.2.0a26

- Input-derived borrowed slice returns, caller lexical loan tracking and rejection of local-storage escapes.
- [305 tests per platform](https://github.com/Vidzzzzz17/rivet/actions/runs/53118990488).

## 1.2.0a25

- Checked finite binary64 arithmetic, explicit conversions, numerical arrays/vectors, scientific notation and scalar C ABI.
- [293 tests per platform](https://github.com/Vidzzzzz17/rivet/actions/runs/53114642012).

Older alphas introduced native C11 compilation, checked integers, contracts, typed ownership, generics, file/TCP I/O, vectors, checked bulk operations, projected borrows, and VM cleanup repairs. See the linked history for their exact scope. Earlier `.rvtc` artifacts may require recompilation from `.rvt` source.
