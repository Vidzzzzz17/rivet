# Persistent native TCP connections (Alpha 37)

The native compiler provides a standalone move-only `SocketHandle` for
successive operations on the same TCP connection. There is no interpreter,
VM, implicit network call or dependency on a language runtime at execution.

```rivet
let host = bytes_from("127.0.0.1")
let request = bytes_from("hello")
let reply = buffer(0)
let conn = socket_handle()

if socket_connect(&host, 12345, &mut conn, 5000) == SocketStatus.Ok
    if socket_send(&mut conn, &request, 5000) == SocketStatus.Ok
        say socket_shutdown_write(&mut conn) == SocketStatus.Ok
        let status = socket_read(&mut conn, &mut reply, 4096, 5000)
        if status == SocketStatus.Ok
            say len(reply)
        end
    end
    say socket_close(&mut conn) == SocketStatus.Ok
end
```

| Operation | Contract |
| --- | --- |
| `socket_handle()` | New closed owner. |
| `socket_connect(&host, port, &mut conn, timeout_ms)` | Numeric IPv4 or IPv6 only; port 1–65535. Existing live connections are not replaced. Failure leaves the owner closed. |
| `socket_send(&mut conn, &bytes, timeout_ms)` | Send the whole bounded buffer, or return an error/timeout. Partial delivery may already have occurred; do not blindly retry. |
| `socket_read(&mut conn, &mut bytes, limit, timeout_ms)` | Receive one nonempty chunk up to 16 MiB or report EOF with an empty buffer. An error/timeout leaves the previous buffer unchanged. TCP has no message boundaries. |
| `socket_shutdown_write(&mut conn)` | Half-close the local write side; subsequent writes return WriteClosed. Further reads remain possible. |
| `socket_close(&mut conn)` | Release the resource and clear its state; explicit close reports OS errors. Reopen the same owner afterward. |
| `socket_is_open(&conn)` | Read local ownership state, not remote reachability. |

Operations return `SocketStatus`: Ok, Closed, AlreadyOpen, InvalidAddress,
InvalidPort, InvalidLimit, InvalidTimeout, SocketError, ConnectError,
SendError, ReceiveError, Timeout, Eof, WriteClosed, or CloseError.
Connect/send/read each use a monotonic deadline of 1–10,000 ms; a series
of calls is not covered by one combined deadline. Connection state persists
after unsuccessful send/read; callers should close if the protocol cannot
recover. A read of EOF is sticky. Half-close and close are immediate OS
operations, not delivery acknowledgement. No operation implies the peer
received or processed its data. Numeric literals follow the strict existing
IPv4/IPv6 rules; mapped, bracketed and scoped literals are rejected.

## Safety boundary

A socket handle may move across native function calls and generic
specializations or participate in a lexical borrow. It cannot be implicitly
copied, moved twice, shared for mutation, or stored inside a vector, record,
or enum. It closes on normal lexical exits, including early return; fatal
process traps rely on OS resource cleanup. Automatic cleanup discards close
errors, so use explicit close if they matter. Windows Winsock startup and
cleanup are balanced per opened connection; POSIX sends suppress SIGPIPE.
I/O and socket construction are unavailable in contracts, isolated parallel
workers, scoped TCP handlers, and scalar C libraries. The read-only local
state predicate is allowed in contracts.

[Persistent listeners and accepted socket owners](native-listener-handles.md) are available in Alpha 38. Use [explicit native hostname resolution](native-resolver.md) before connecting by numeric address. There is no deadline-aware DNS, TLS, async I/O, user-facing descriptor or cross-thread sharing yet. Connections
use normal process network permissions. Test on your own authorized endpoint.

```sh
rivet build examples/systems/tcp_stream.rvt -o tcp_stream
./tcp_stream 127.0.0.1 12345 hello
```

Use the existing scoped TCP echo server on a free port. The example sends
a request, half-closes, and streams replies up to 1 MiB; errors can leave
partial console output. It is included in the checksummed preview package.
