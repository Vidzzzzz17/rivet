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
solver. Dynamic vector holes, reference escapes, and partial state
changes to owners outside repeating loops remain deliberately unsupported.
