# Recoverable native I/O and bounded TCP (alpha 12)

Rivet's native compiler now provides recoverable file reads and writes, and an
actual TCP byte-stream client. Generated C uses the OS networking API; the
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
- Allocation failure still traps. File paths retain the printable-ASCII
  requirement and maximum 4096 bytes. OS permissions apply; Rivet is not a sandbox.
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
HTTP, TLS, DNS, IPv6, or general bidirectional socket support.

| Parameter | Constraint |
| --- | --- |
| Host | numeric IPv4 dotted-decimal address (no DNS lookup) |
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
I/O, listening sockets, TLS, IPv6/DNS, arbitrary FFI, and general lifetimes.
