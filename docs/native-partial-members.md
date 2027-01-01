# Checked partial record ownership (Alpha 50)

For the Alpha 51 nested extension, see [nested ownership paths](native-nested-partial.md).

A uniquely owned local record can transfer one direct owned field and
keep its intact siblings. No storage is copied. The compiler tracks
which member may be missing; whole-record moves, whole-record borrows
and reads or borrows of that member are rejected until it is restored.

```rivet
struct Packet
    field header:bytes
    field payload:bytes
end
let h=bytes_from("header")
let p=bytes_from("payload")
let packet=Packet(move(h),move(p))
let detached=take_member(&mut packet.payload)
say_utf8(&packet.header)
restore_member(&mut packet.payload,move(detached))
let whole=move(packet)
```

`take_member` requires an explicit exclusive borrow of one direct owned
field in a local record. The record must be uniquely owned (not a
borrowed parameter or vector element). If it is partially moved already,
other initialized fields may still be read, written or independently
borrowed. An outstanding loan of the record prevents another partial move.

`restore_member` is a standalone statement, not an expression. It
requires a field known to be missing or possibly missing. Its new owner
is fully evaluated under an exclusive root loan before publication.
Across control-flow joins, the compiler conservatively unions missing
fields. If a field is still live on one branch, restoring it drops that
old owner; if it is absent, the moved descriptor is already empty. The
same field becomes initialized on every continuing path. To swap a fully
live owner and keep the original, use `replace_owned` instead.

Scope/return/loop cleanup drops intact members exactly once; a missing
child has an empty runtime ownership descriptor. Alpha 51 supports nested paths; Alpha 52 supports temporary extraction
inside repeating loops with a checked invariant at every edge. Dynamic
vector holes, borrowed-record extraction, changes to loop-carried
ownership state and arbitrary escaping references remain unsupported. Partial moves are forbidden in contracts
and restricted worker/library contexts.
