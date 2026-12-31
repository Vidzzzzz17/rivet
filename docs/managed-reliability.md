# Managed execution reliability — Alpha 18

These changes apply to the dynamic AST interpreter and stack VM, not the
native static ownership system. They close specific reproducible failures,
not a proof of the entire compiler's correctness.

## Advisory contract analysis

Calls conservatively invalidate scalar facts about names that may be
lexically reassigned anywhere in the program, including nested closures.
Captured facts that could change are not assumed at function declaration
time. Arguments are analyzed in actual left-to-right evaluation order.
Effectful branch conditions do not introduce stale refinements. Unknown
proof obligations remain RUNTIME, rather than claiming PROVEN.
This is a conservative local analysis, not an interprocedural purity proof.
Runtime guards remain enabled even for PROVEN reports.

## Struct invariants

Instances with invariants validate before external field access and method
entry, after construction, and after an outermost direct field write or
method call. Nested method updates on the same instance share its active
mutation boundary, permitting temporary inconsistent intermediate fields.
Direct field binding changes are rolled back if the outer operation raises
or fails its invariant. Checks are guarded against recursive validation.
Direct writes while evaluating an invariant are refused.

Invariants should be side-effect-free. This is **shallow field-binding
rollback**, not general transactions or alias tracking: mutations through a
shared list/map, global changes, I/O and other side effects are not undone.
An externally mutated nested value is checked when the owning instance is
accessed again; it is not monitored continuously. Such an invalid instance
cannot be read normally until the underlying alias is repaired. Snapshot
values captured by old() are detached value graphs, not live instances.

## Ranges and structural values

Managed ranges retain exact arbitrary-precision length and indexed access.
Range slicing selects directly from the lazy range; it materializes only the
requested slice into a list. A slice larger than 1,000,000 elements raises a
catchable RuntimeError rather than attempting unlimited allocation.
Recursive lists/maps/instances display a cycle as `<cycle>`. Equality
compares cyclic structural graphs using visited object pairs, and old()
snapshots preserve repeated references and cycles. Operations on graphs
nested beyond 100 levels raise a catchable RuntimeError. These are specific
resource limits, not a general memory or CPU quota.

## Serialized bytecode

RVTC v2 remains the format. The loader rejects invalid UTF-8/JSON, invalid
metadata, unknown opcodes, wrong operand types, invalid constant/old indices,
out-of-bounds jumps, malformed handlers and nested code beyond depth 64.
Files larger than 16 MiB are refused by the loader and serializer.
The CLI reports a controlled diagnostic instead of a Python exception for
malformed bytecode execution errors. This is not a full control-flow or stack
verifier; bytecode can contain executable instructions and is **not a
sandbox**. Run only trusted source or compiled bytecode.

## Verification

The Alpha 18 regression suite covers the previous captured binding,
invariant mutation, large range, cyclic snapshot/format and malformed
bytecode reproductions, plus evaluation order, multi-field updates, aliases,
deep values, optimized and unoptimized VM execution, and RVTC round trips.
The full compiler and native test suites remain required. Rivet is still an
experimental alpha; see the [completion gates](completion-plan.md).
