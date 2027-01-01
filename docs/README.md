# Rivet documentation

This is the canonical codebase's reference index. Rivet is an experimental compiler; the managed interpreter/VM and native systems subset differ.

## Get started and language
- [Native compiler and verification](native.md)
- [Native static types](native-types.md)
- [Generic functions](native-generics.md) and [generic data types](native-data-generics.md)
- [Enums and exhaustive matching](native-enums.md)
- [Native numerics](native-numerics.md)
- [Runnable examples](../examples/)

## Memory and I/O
- [Borrow rules](native-borrows.md), [heap buffers](native-heap.md), [slices and returned views](native-views.md)
- [UTF-8 strings](native-strings.md), [vectors](native-vectors.md), [bulk vector operations](native-bulk.md)
- [Owned records](native-owned-records.md)
- [Runtime and packaging](native-runtime.md), [OS operations](native-os.md), [TCP and file I/O](native-io.md)

## Compiler, project and editor tooling
- [Native ABI and optimizer levels](native-abi.md), [trusted C imports](native-foreign.md)
- [Modules](native-modules.md), [locked projects](native-projects.md)
- [Basic language server](language-server.md)
- [Proof certificates and scope](proof-certificates.md)

## Reliability and release
- [Managed reliability](managed-reliability.md), [VM unwinding](vm-unwinding.md)
- [Roadmap](roadmap.md), [completion plan](completion-plan.md), [release readiness](release-readiness.md)
- [Repository guide](repository.md), [security policy](../SECURITY.md)
- [Website source and rebuild](../website/README.md)

- [Static native traits and implementations](native-traits.md)
