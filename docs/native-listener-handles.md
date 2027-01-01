# Persistent native TCP listeners (Alpha 38)

A `ListenerHandle` owns a real native listening TCP socket. Each accepted
connection becomes a separate [SocketHandle](native-socket-handles.md).
Closing or moving a listener does not close already accepted streams.

```rivet
let host = bytes_from("127.0.0.1")
let server = listener_handle()
let client = socket_handle()

if listener_open(&host, 12345, &mut server, 16) == ListenerStatus.Ok
    if listener_accept(&mut server, &mut client, 5000) == ListenerStatus.Ok
        say listener_close(&mut server) == ListenerStatus.Ok
        let bytes = buffer(0)
        if socket_read(&mut client, &mut bytes, 4096, 5000) == SocketStatus.Ok
            say socket_send(&mut client, &bytes, 5000) == SocketStatus.Ok
        end
    end
end
```

| Operation | Contract |
| --- | --- |
| `listener_handle()` | New closed owner. |
| `listener_open(&host, port, &mut listener, backlog)` | Strict numeric IPv4/IPv6 bind and listen; port 0 asks the OS for an ephemeral port. Port range 0–65535, backlog 1–128. Failure leaves a closed owner unchanged. |
| `listener_accept(&mut listener, &mut client, timeout_ms)` | Bounded 1–10,000 ms accept. Target must be a closed live SocketHandle; errors/timeouts leave it closed and the listener available. |
| `listener_port(&listener)` | Local bound port, or 0 when closed. |
| `listener_is_open(&listener)` | Local descriptor state, not a reachability check. |
| `listener_close(&mut listener)` | Releases the listener but not accepted connections; recoverable close status. |

`ListenerStatus`: Ok, Closed, AlreadyOpen, TargetOpen, InvalidAddress,
InvalidPort, InvalidBacklog, InvalidTimeout, SocketError, BindError,
ListenError, AcceptError, Timeout, CloseError.
Numeric address validation follows the existing strict literal policy
(including IPv6-only socket mode). Windows sets exclusive-address-use,
rather than opting into port sharing; POSIX sets SO_REUSEADDR to permit
rebind after a previous connection enters TIME_WAIT. An existing live
listener cannot be silently replaced. Binding a wildcard exposes the
service to reachable interfaces; use loopback unless deliberately serving
other authorized machines. Bind/listen are local OS operations; only accept
uses a per-call deadline. TCP has no message boundaries.

## Ownership boundary

Listeners and accepted connections are standalone, move-only resources.
Functions, concrete generic specialization and lexical shared/exclusive
borrows are supported. No copying, containers, shared mutation, escaping
references or cross-thread sharing. Normal scope exits close each owned
resource once. Explicit close reports errors; automatic cleanup discards
them. Fatal traps rely on the OS. Accepted Windows sockets retain their own
Winsock startup reference. Actual loopback tests independently close the
listener while continuing both accepted streams, then verify EOF and cleanup.
Construction and I/O are prohibited in contracts, scalar C exports, scoped
TCP handlers and parallel workers; read-only port/open predicates are
permitted in contracts. Implicit DNS, TLS, async, remote endpoint queries and
general native thread sharing remain future work.

```sh
rivet build examples/systems/tcp_listener.rvt -o tcp_listener
./tcp_listener 12345
```

The packaged sample accepts exactly two loopback connections and echoes
one byte per connection. Connect with a client you control.
