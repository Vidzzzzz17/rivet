# Recoverable native I/O and bounded TCP

Rivet's native compiler now provides recoverable file reads and writes, and an
actual TCP byte-stream client and scoped listening server. Generated C uses the OS networking API; the
compiled executable runs without Python or Rivet installed. This is an
experimental foundation, not a general async runtime or a complete network stack.

## File I/O with explicit outcomes

```rivet
let path=bytes_from("input.bin")
let contents=bytes_from("previous data")
let status=try_read_file(&path,&mut contents,1048576)
if status==FileStatus.Ok
    say len(contents)
else
    say "Could not read the complete file."
end
```

- `try_read_file(&path,&mut contents,limit)` returns `FileStatus`.
  On success, the entire binary input replaces the existing owned buffer.
  Zero-length reads succeed for empty files. Invalid path/limit, failed
  open/read/close, and oversized files return a status and preserve all previous
  contents. No silent truncation.
- `try_write_file_new(&path,&contents)` returns `FileStatus`. It exclusively
  creates a new file, never overwrites an existing destination. A failed write
  may leave a partial *new* file; there is no atomic rename or durability claim.
- Allocation failure still traps. File paths use 1–4096 non-NUL bytes: POSIX native bytes
  or strict UTF-8 on Windows (no ASCII controls). OS permissions apply; Rivet is not a sandbox.
- Existing trapping `read_file` and `write_file_new`, and recoverable
  `copy_file_new`, retain their behavior.

## TCP request / response

```rivet
let host=bytes_from("127.0.0.1")
let request=bytes_from("hello")
let response=buffer(0)
let status=tcp_exchange(&host,12345,&request,&mut response,65536,1000)
if status==NetStatus.Ok
    say_utf8(&response)
else
    say "Exchange failed."
end
```

This call requires a server that reads until EOF from the request side and
then returns a response and closes its sending side. TCP streams have no
message boundaries; this protocol is intentionally small and does not claim
HTTP, TLS, DNS, or general bidirectional socket support.

| Parameter | Constraint |
| --- | --- |
| Host | bare numeric IPv4 or IPv6 literal (no DNS lookup; see below) |
| Port | i64 1–65535 |
| Request | shared borrow of owned bytes; arbitrary binary data |
| Response | exclusive mutable borrow; previous contents preserved on any returned error |
| Limit | maximum incoming bytes 0–16 MiB; too-large input returns error |
| Deadline | one monotonic timeout covering connection, send, and response, 1–10000 ms |

Results use a normal enum: `NetStatus.Ok`, `InvalidAddress`, `InvalidPort`,
`InvalidLimit`, `InvalidTimeout`, `SocketError`, `ConnectError`,
`SendError`, `ReceiveError`, `TooLarge`, `Timeout`. No response data is
committed on an error. A remote server may already have received a partial or
complete *request* before a timeout or network failure; retries are not
automatically safe. Socket resources are closed on every returned status.
Allocation failure traps. On platforms lacking per-socket broken-pipe
suppression, the standalone networking program ignores SIGPIPE so errors can
be reported rather than terminating unexpectedly.

The compiler rejects overlapping mutable/shared loans and forbids file/network
effects in native contracts or structured worker call graphs. No automatic
network operation occurs at compile time. The user program explicitly chooses
the endpoint; only test loopback fixtures are used in CI.

```sh
python -m rivet build examples/systems/tcp_client.rvt -o tcp_client
./tcp_client 127.0.0.1 12345 hello
python -m rivet build examples/systems/recoverable_file.rvt -o recoverable_file
./recoverable_file input.bin new-output.bin
```

Use a real listening server you own or are authorized to test. On Windows use
.exe output names. The native compiler supplies Winsock linkage
(`-lws2_32`) when networking is used; when compiling emitted C manually,
include that library on Windows. Unix uses POSIX sockets and no new library.
No dependency is downloaded. This native subset still omits asynchronous
I/O, TLS, DNS, arbitrary FFI, general lifetimes.

## Scoped TCP listeners

```rivet
fn echo(request:&bytes, reply:&mut bytes):bool
    append_bytes(&mut reply,&request)
    return true
end

let address = bytes_from("127.0.0.1")
let status = tcp_serve(&address,12345,echo,1,65536,65536,5000)
say status==ServerStatus.Ok
```

This native-only intrinsic creates a real nonblocking IPv4 or IPv6 listening socket
and sequentially serves the specified number of clients. For each accepted
connection it reads arbitrary binary request bytes until the peer half-closes
its sending side, calls the declared handler with separate fresh buffers,
then sends the handler's reply and closes the connection. An empty request
or reply is legal. This matches the earlier `tcp_exchange` protocol, not HTTP.

| Parameter | Constraint |
| --- | --- |
| Address | Explicit numeric IPv4 or IPv6 bind address; normally 127.0.0.1 or ::1 for local applications |
| Port | 1–65535; no automatic port allocation |
| Handler | Static, concrete function `fn(&bytes, &mut bytes):bool`; true sends the reply, false rejects |
| Count | 1–128 sequential clients, backlog 8 |
| Request limit | 0–16 MiB, exact-boundary probe prevents truncation |
| Reply limit | 0–16 MiB, checked before any reply bytes are sent |
| Timeout | Single monotonic I/O deadline 1–10000 ms, covering accept, all receives and sends and all client slots |

Handler code can use ordinary computation, checked memory, borrowed inputs,
local owned values and declared helper functions. It cannot perform console,
file, network or parallel-worker effects, directly or through helper calls.
The absolute deadline is rechecked when the handler returns, **not a CPU
preemption guarantee**: a handler can diverge or trap, as ordinary Rivet code
can. The reply size is checked after the handler returns; temporary allocations
inside the handler retain ordinary Rivet bounds, not a global memory quota.
The handler's immutable request and mutable response cannot escape using
persistent references. Each request starts with a new empty response.

The distinct `ServerStatus` enum preserves existing exhaustive `NetStatus`
matches: Ok, InvalidAddress, InvalidPort, InvalidLimit, InvalidTimeout,
InvalidCount, SocketError, BindError, ListenError, AcceptError, ReceiveError,
SendError, TooLarge, ReplyTooLarge, HandlerRejected, Timeout.
The first returned error stops the whole invocation; earlier clients may
already have received their replies and transport errors may leave a partial
reply. No retries or transactional network guarantees. Both sockets and
temporary buffers are closed/dropped on every returned status; allocation
failure or a native trap terminates the standalone program. A failed request
does not expose a partial request to the callback. Over-limit/rejected replies
are not sent. The OS may reset rather than orderly close an errored connection.

Bind only to an address you intend to expose. `127.0.0.1` and `::1` are
local-only. Binding `0.0.0.0` exposes all IPv4 interfaces; binding `::` exposes
all IPv6 interfaces subject to OS permissions/firewall. IPv6 sockets explicitly
enforce IPV6_V6ONLY (including wildcard listeners), independent of OS defaults.
There is no implicit dual-stack listener; choose the intended address family. There is no authentication, encryption, concurrency,
or application-protocol parsing. On Windows exclusive address use is enabled;
on Unix SO_REUSEADDR permits normal restart after TIME_WAIT without enabling
SO_REUSEPORT. No network side effects occur at compile time.

```sh
rivet build examples/systems/tcp_server.rvt -o tcp_server
rivet build examples/systems/tcp_client.rvt -o tcp_client
# In two terminals:
./tcp_server 12345
./tcp_client 127.0.0.1 12345 hello
```

Use a free local port. On Windows choose .exe names. The client prints hello,
and the server reports that it served one request. The server test suite uses
actual loopback connections, binary/empty/exact-limit requests, multiple
sequential clients, native-to-native interoperation, bind collision,
timeouts, rejection and size violations. External hosts are not contacted.

## IPv6 numeric addresses

Both existing TCP intrinsics accept bare IPv6 literals, including compressed
(`::1`) and expanded (`0:0:0:0:0:0:0:1`) forms. They parse a bounded
ASCII literal of at most 45 bytes with the platform's numeric-only
address parser, without DNS or external resolution. The address family
is chosen explicitly; IPv4 behavior and both status enums are unchanged.
An invalid literal, hostname, URL or bracketed endpoint,
interface-zone/scope ID such as `fe80::1%eth0`, embedded NUL, or IPv4-mapped
IPv6 address such as `::ffff:127.0.0.1` is rejected with InvalidAddress.
Port is always a separate argument; bare colon-separated hex groups are
parsed as IPv6 address groups, not ports. Use a dotted IPv4 literal for IPv4
peers. Link-local addresses requiring
an interface scope are not supported. An unavailable IPv6 socket returns
SocketError; normal connection, bind and I/O errors retain their statuses.
The same one absolute monotonic I/O deadline, request/reply limits, cleanup
and prior-response preservation apply across address families.

For native IPv6 echo on a machine with IPv6 loopback enabled:

```sh
rivet build examples/systems/tcp_ipv6_server.rvt -o tcp6_server
rivet build examples/systems/tcp_client.rvt -o tcp_client
# In two terminals, using a free port:
./tcp6_server 12345
./tcp_client ::1 12345 hello
```

On Windows use .exe output names. The listener binds only `::1`, not every
interface, and accepts one request before exiting. Automated tests cover
native-to-native and Python-to-native loopback interoperability, mixed
binary/empty buffers, exact and exceeded limits, malformed addresses,
bind collisions, timeout/rebind and recoverable responses; Linux tests
also run generated C with UBSan and tracked heap balance. IPv6-disabled
test hosts explicitly skip loopback execution; a skip is not a pass.

## Persistent streams (Alpha 36)

The [FileHandle resource API](native-file-handles.md) adds checked, recoverable successive reads and writes without reopening a file. Existing one-shot I/O and TCP contracts remain unchanged.

## Persistent TCP connections (Alpha 37)

The [SocketHandle API](native-socket-handles.md) adds independently bounded connect, send, read, write shutdown and close operations with unique ownership. The earlier one-shot client and scoped listener are unchanged.

## Persistent TCP listeners (Alpha 38)

The [ListenerHandle API](native-listener-handles.md) binds and listens once, accepts independent owned connections, and releases resources automatically. The scoped listener remains available.
