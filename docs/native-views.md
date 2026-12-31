# Lexical borrowed views (Alpha 19)

Native Rivet now supports **non-owning, zero-copy slices** of local fixed arrays,
owned bytes and vectors. A view is tied to the lexical block that creates it.
The root stays borrowed until that block exits, even after the last use.
No heap allocation or copy is performed when making a view.

```rivet
let nums:Vec[i64]=vec()
push(&mut nums,10)
push(&mut nums,20)
if true
    let part=view(&mut nums,0,2)
    part[1]+=5
    say len(part)
end
say nums[1]
push(&mut nums,30)
```

Output: 2, 25. Start is inclusive; end is exclusive. Bounds and nonempty
indices are checked, as for native arrays and vectors. Empty views are valid.
A view's element type is inferred from its root, including copyable nominal
vector values. Index reads copy individual elements. Mutable views permit
indexed assignment and compound assignment without resizing the root.

## Lifetime and alias rules

- `let part=view(&root,start,end)` holds a shared loan. Multiple shared views
  and reads of the root are allowed; all writes, resizing, exclusive loans and
  ownership transfer of the root are rejected while any shared loan survives.
- `let part=view(&mut root,start,end)` holds an exclusive loan. Direct root
  reads/writes, other views and conflicting calls are rejected.
- The loan begins before start and end are evaluated. Compute bounds that
  access the exclusively borrowed root before creating the view.
- Views may be created from a call-scoped shared or exclusive reference,
  subject to the existing mutability and alias rules.
- A view is a local descriptor only: it cannot be copied, reassigned, returned,
  passed to an ordinary function, stored in a record/vector, or used as the root
  of a second view. No explicit view type annotation is needed or allowed.
- Lexical scopes release loans automatically. After the block, owners can
  again be moved, resized or mutably borrowed. Nested blocks, loops and early
  returns do not extend a view beyond its lifetime.

This is an actual lexical loan mechanism, not generalized lifetime inference,
persistent references between arbitrary functions, or field-splitting
analysis. All loans conservatively cover the whole root, even disjoint slices.
The compiler still rejects unsupported escaping aliases. The native C11
backend emits const or mutable data/length descriptors. Empty views have no
dereferenceable pointer. This is not a formal proof of the whole compiler.

Try `python -m rivet build examples/systems/views.rvt -o views.exe` on Windows,
or use `-o views` on Linux/macOS. Tests cover successful mutation, read-only
access, conflicting aliases/resize/move, escape attempts, bounds, early loop
exits and UBSan/heap balance.
