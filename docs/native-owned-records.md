# Move-only native records (Alpha 22)

Records can contain bytes, native vectors (including nested owner vectors),
and earlier-defined owned records. Copyable records retain their original
value semantics. A concrete record with any owned field is itself a unique
owner; passing or returning it transfers the whole record, never its payload
allocations. Generic records specialize to copyable or owned layouts based
on their concrete fields.

```rivet
struct Packet
    field id:i64
    field body:bytes
end

let text=bytes_from("hello")
let packet=Packet(7,move(text))
packet.body[0]=u8(72)
say packet.id
say len(packet.body)
let body=take_field(move(packet),"body")
say_utf8(&body)
```

Output: 7, 5 and Hello on separate lines.

- Constructors require explicit move(local_owner) for each owned field.
  Copyable fields use ordinary expressions.
- Whole-record move, owned parameters and owned return values use the
  checked move path. Ordinary copy and reassignment are rejected.
- Copyable fields, len(record.buffer), and checked byte/vector element
  reads/writes are direct projections without copying the enclosing record.
  Shared references cannot write. Root ownership is rechecked after index
  expressions and RHS calls, and mutable operations honor existing loans.
- take_field(move(record),"field") consumes an entire record and returns
  one owned field. Remaining owned fields are recursively destroyed.
  This is not a partial move: the original record cannot be used afterward.
- Normal lexical exit, break, continue and return recursively release
  owned fields in reverse declaration order. No garbage collector.
  The existing standalone checked traps terminate the process.

Owned fields cannot be assigned directly, copied into a slice, or used as escaped references. Alpha 42 permits explicit checked owned replacement (below). Alpha 24 enables checked projected borrowing with whole-root loans. Alpha 23 supports owned enum payloads and vectors of owned records, with typed destruction. Whole-record reference parameters work
with the same conservative loan checks as other native types. Record
definitions remain nonrecursive and bounded by the 16 KiB value limit.
The native C ABI and isolated worker effect restrictions remain intact.

See [the real native example](../examples/systems/owned_records.rvt) and
[completion plan](completion-plan.md). Alpha 22 is an experimental native
milestone, not a complete Rust-style memory model.


## Alpha 42: replace an owned subvalue

A record field or vector element can transfer its previous unique owner
while preserving the enclosing container and installing a fully initialized
replacement:

```rivet
struct Packet
    field id:i64
    field body:bytes
end
let text=bytes_from("before")
let packet=Packet(42,move(text))
let previous=replace_owned(&mut packet.body,bytes_from("after"))
say_utf8(&previous)
say_utf8(&packet.body)
say packet.id
```

The same operation works for `replace_owned(&mut items[index],move(new))`
on `Vec[bytes]` or other owned element types, including vectors of
move-only records/enums and nested vectors. The target must be an explicit
exclusive checked projection ending in an owned value. The replacement
must be an owned expression of the exact same type, for example
`move(local_owner)`, a new buffer, or a function returning a unique owner.
An ordinary copied field or mismatched scalar is rejected.

The compiler registers the exclusive projected loan before evaluating an
index or replacement expression, checks the target address once, and
materializes the new owner before moving the old descriptor out. No
user expression executes during the exchange. The old owner is returned
as an owned result, which must be bound or returned. The parent remains
initialized; unrelated fields and the vector length/capacity are unchanged.
Disjoint known literal element/field replacements may compose, but unknown
index overlap is conservatively rejected. Moving, resizing or mutating
overlapping storage during replacement is rejected. The prior owner and
the replacement are separately cleaned up exactly once on normal scope
exit, including nested owner trees.

This operation exposes no raw pointer and does not leave a moved-out hole.
Direct assignment of owning fields, arbitrary partial moves, escaped
references, and generalized lifetime inference remain unsupported.
