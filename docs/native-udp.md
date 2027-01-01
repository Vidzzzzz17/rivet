# Native UDP datagrams (Alpha 49)

`udp_exchange` is a scoped native operation. It sends one UDP datagram
to an explicitly selected numeric IPv4 or IPv6 peer and receives the
first datagram from that peer. The socket is closed before returning.
It does not resolve hostnames, retransmit, concatenate messages, expose
raw handles or imply delivery, ordering, reliability or authentication.

```rivet
let host = bytes_from("127.0.0.1")
let request = bytes_from("ping")
let reply = bytes_from("keep")
let result = udp_exchange(&host, 12345, &request, &mut reply, 4096, 500)
if result == NetStatus.Ok
    say len(reply)
else
    say "No valid reply"
end
```

The port must be 1–65535. Request length and reply limit must be
0–65,507 bytes; an empty datagram is not EOF. The deadline is 1–10,000
milliseconds and covers socket setup, send and receive using the existing
monotonic deadline. The operation reuses the explicit borrow and
`NetStatus` rules of `tcp_exchange`. `InvalidLimit` also covers an
oversized request. `TooLarge` is returned for a datagram beyond the
requested receive bound, including Windows' message-size error.
Large messages may require a larger socket buffer than the OS default.
Rivet requests bounded per-socket space; it never changes system-wide
network settings. The OS may deny the request or the network may reject
the datagram, producing a recoverable error. No partial
data is published. Every failure leaves the previous reply untouched.
This operation is forbidden in contracts and restricted workers.

The native CLI example is `examples/systems/udp_client.rvt`; run against
a local service you control. Persistent UDP sockets, broadcast/multicast,
general asynchronous readiness and TLS/DTLS remain open.
