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

Owned fields cannot be replaced directly, copied into a slice, or used as escaped references. Alpha 24 enables checked projected borrowing with whole-root loans. Alpha 23 supports owned enum payloads and vectors of owned records, with typed destruction. Whole-record reference parameters work
with the same conservative loan checks as other native types. Record
definitions remain nonrecursive and bounded by the 16 KiB value limit.
The native C ABI and isolated worker effect restrictions remain intact.

See [the real native example](../examples/systems/owned_records.rvt) and
[completion plan](completion-plan.md). Alpha 22 is an experimental native
milestone, not a complete Rust-style memory model.
