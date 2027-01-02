# Native i64 channels

Alpha 70 introduces an owner-managed, bounded FIFO of signed i64 values.
Its queue state is protected by a single native mutex; condition-variable
waits release that mutex and wake on changes instead of busy-waiting.
A channel owns its synchronized storage and cannot be moved or dropped
while its scoped workers hold shared references.

```rivet
fn producer(c:&ChannelI64,n:i64):i64
    for i in 0..n
        if channel_send(&c,i,1000)!=ChannelStatus.Ok
            return -1
        end
    end
    channel_close(&c)
    return n
end

fn consumer(c:&ChannelI64,n:i64):i64
    let total=0
    let value=0
    for i in 0..n
        if channel_receive(&c,1000,&mut value)!=ChannelStatus.Ok
            return -1
        end
        total=total+value
    end
    return total
end

let queue=channel_i64(16)
let pair=channel_pair(&queue,producer,100,consumer,100)
say pair[0]
say pair[1]
```

- `channel_i64(capacity)`: capacity 1–1,024, isolated owned queue.
- `channel_send(&queue,value,timeout_ms)`: Ok if queued, Closed if the
  channel is closed, Timeout if it stays full through the wait.
- `channel_receive(&queue,timeout_ms,&mut out)`: Ok removes the oldest
  value and writes out; Timeout and Closed leave out unchanged. After
  close, already buffered values remain readable until drained.
- `channel_close(&queue)`: closes once, wakes blocked workers, returns
  true for first close and false for subsequent calls.
- `channel_pair(&queue,worker1,arg1,worker2,arg2)`: runs two scoped workers
  and joins before returning their results. Each worker must have the
  signature `fn(&ChannelI64,i64):i64`. They can perform channel operations
  and checked pure computation, but cannot call external I/O, spawn further
  workers, use arbitrary shared/owned resources, or let the loan escape.

Timeout 0 is a non-waiting attempt at the queue; positive waits are
bounded to 60,000 ms. Mutex acquisition and OS scheduling are not
hard-real-time deadlines. Invalid capacity or timeout traps; native
synchronization errors trap. The wait budget uses monotonic time;
spurious wakes recheck state and deadline. Closing during a wait wakes
the worker. FIFO ordering is the order values were successfully enqueued;
no fairness guarantee between competing producers or consumers.

The owner can move but cannot be embedded inside a vector/record/enum
or exposed to a native C ABI. No detached tasks, arbitrary message types,
async executor, cancellation, or global channels are implied.

On a Linux host with a working ThreadSanitizer runtime, run
`PYTHONPATH=. python tests/native_channel_tsan.py` for a 10,000-message
FIFO contention fixture. This is a targeted race test, not a whole-language
soundness proof.
