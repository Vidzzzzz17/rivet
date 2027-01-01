# Rivet reference

The native compiler and managed runtime support distinct language subsets. Begin with the guide for the toolchain you intend to use.

## Start here

[Installation and toolchain](toolchain.md) · [Native compiler](native.md) · [Examples](../examples/) · [Repository architecture](repository.md)

## Language

| Topic | Reference |
| :--- | :--- |
| Types and data | [Static types](native-types.md) · [Enums](native-enums.md) · [Owned records](native-owned-records.md) |
| Abstraction | [Generic functions](native-generics.md) · [Generic data](native-data-generics.md) · [Traits](native-traits.md) |
| Arithmetic | [Native numerics](native-numerics.md) |
| Memory | [Borrowing](native-borrows.md) · [Heap buffers](native-heap.md) · [Slice views](native-views.md) · [Partial record ownership](native-partial-members.md) · [Nested ownership paths](native-nested-partial.md) · [Range borrows](native-range-borrows.md) |
| Collections | [UTF-8](native-strings.md) · [Vectors](native-vectors.md) · [Bulk operations](native-bulk.md) |
| Runtime | [OS](native-os.md) · [Atomic concurrency](native-atomics.md) · [Parallel map](native-parallel-map.md) · [Host resolution](native-resolver.md) · [UDP datagrams](native-udp.md) · [Persistent file handles](native-file-handles.md) · [Persistent TCP](native-socket-handles.md) · [TCP listeners](native-listener-handles.md) · [I/O and TCP](native-io.md) · [Packaging and benchmarks](native-runtime.md) |
| Interop | [ABI and optimization](native-abi.md) · [Slice exports](native-abi-spans.md) · [C imports](native-foreign.md) · [Numeric spans](native-foreign-spans.md) · [Byte-span imports](native-foreign-bytes.md) |

## Tools and reliability

- [Modules](native-modules.md) · [Locked projects](native-projects.md) · [Language server](language-server.md) · [VS Code extension](../editors/vscode/README.md) · [GitHub language recognition](github-language-recognition.md)
- [Managed reliability](managed-reliability.md) · [VM unwinding](vm-unwinding.md) · [Managed debugger](managed-debugger.md) · [Native property corpus](native-property-corpus.md) · [Proof certificates](proof-certificates.md)
- [Security model](security-model.md) · [Security reporting](../SECURITY.md)

## Project status

[Roadmap](roadmap.md) · [Completion plan](completion-plan.md) · [Release readiness](release-readiness.md) · [Alpha 30 packages](RELEASE-ALPHA30.md) · [Change log](../CHANGELOG.md) · [Website](../website/README.md)
