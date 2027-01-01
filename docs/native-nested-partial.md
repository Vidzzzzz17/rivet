# Nested checked partial ownership (Alpha 51)

Alpha 51 extends the direct-member operations of Alpha 50 to paths of
up to 64 statically named fields through uniquely owned local records.
It never transfers an entire enclosing allocation merely to select an
owned child.

```rivet
let extracted = take_member(&mut packet.inner.body)
say_utf8(&packet.inner.metadata)
say_utf8(&packet.header)
restore_member(&mut packet.inner.body, move(extracted))
let whole = move(packet)
```

The compiler treats each missing path as an unavailable subtree. A use
that overlaps a missing ancestor or descendant is rejected, while a
disjoint intact sibling remains accessible. At conditionals and
exhaustive matches, the possible missing-path sets are joined
conservatively. Borrowed record parameters, active loans and indexed
paths cannot be partially moved.

Restoring a missing path or an ancestor of one or more missing children
is a standalone operation. The replacement is initialized before the
old subtree is dropped. Recursive cleanup destroys only the still-live
children; already moved descriptors are empty. Installing the complete
replacement clears all missing paths inside it. Restoring a descendant
through an ancestor that may itself be absent is rejected.

Direct and nested record ownership are not a general borrow/lifetime
solver. Dynamic vector holes, reference escapes, and loop-carried ownership
state changes remain deliberately unsupported.

## Alpha 52: balanced partial ownership inside loops

An outer record can temporarily lose a field within either a native
`for` or `while` loop, if its conservative missing-path state matches
the entry state at normal fallthrough, every `break` and `continue`,
and after evaluating a while condition. Nested loops check their own
entry state. For example:

```rivet
for i in 0..3
    let part = take_member(&mut packet.inner.body)
    say_utf8(&part)
    restore_member(&mut packet.inner.body, move(part))
end
```

A loop may execute zero times, so subsequent code uses the same
conservative state as before entry. It is not a general data-flow
fixed-point solver: changed entry states, whole outer-owner moves,
and even some safe but unproven control-flow paths remain rejected.
