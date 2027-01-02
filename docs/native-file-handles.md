# Persistent native file handles (Alpha 36)

The native compiler provides a standalone move-only `FileHandle` resource.
Unlike a one-shot file buffer, an opened handle can read or write successive
chunks without reopening the stream.

```rivet
let path = bytes_from("input.txt")
let file = file_handle()
let status = file_open_read(&path, &mut file)

if status == HandleStatus.Ok
    let chunk = buffer(0)
    let read_status = file_read(&mut file, &mut chunk, 4096)
    if read_status == HandleStatus.Ok
        say len(chunk)
    end
    say file_close(&mut file) == HandleStatus.Ok
end
```

## API

| Operation | Result and behavior |
| --- | --- |
| `file_handle()` | Creates a closed, uniquely owned resource. |
| `file_open_read(&path, &mut file)` | Opens an existing input in binary read mode. |
| `file_open_write_new(&path, &mut file)` | Exclusively creates a new binary output; never truncates an existing path. |
| `file_read(&mut file, &mut buffer, limit)` | Reads 1–16,777,216 bytes at most; returns `Ok` with the bytes or `Eof` and an empty buffer. Invalid mode/limit/I/O error preserves the previous output buffer. |
| `file_write(&mut file, &buffer)` | Writes a bounded byte buffer; a failure can leave partially written output. |
| `file_flush(&mut file)` | Flushes buffered output, reporting a recoverable write error. |
| `file_close(&mut file)` | Closes and clears the stream even if close reports an error. The same owner can then be reopened. |
| `file_is_open(&file)` | Inspects open/closed state without I/O. |

The original I/O operations (excluding the constructor and open-state predicate) return
`HandleStatus`: `Ok`, `Closed`, `AlreadyOpen`, `InvalidPath`,
`OpenError`, `InvalidLimit`, `WrongMode`, `ReadError`, `WriteError`,
`CloseError`, or `Eof`. An already open handle is not silently replaced.
Path validation accepts the same non-NUL native path bytes (1–4096,
strict UTF-8 without ASCII controls on Windows) as other native file APIs.

## Ownership and lifetime

A file handle is a standalone owner. It cannot be copied, placed in a vector,
record or enum, implicitly transferred, moved twice, or manipulated via a
shared reference. Transfers require `move(handle)`; a function can accept or
return a handle (including through a concrete generic specialization). Native
lexical reference returns can borrow an existing handle.

On normal lexical scope exits, return, break, continue and explicit entry
exit the compiler closes each live handle once. Closing a closed owner
returns `Closed`. Automatic drop discards close errors, so use explicit
`file_flush` and `file_close` when detecting output errors matters.
On a fatal trap the OS closes process resources; this is not transactional
file output. A partial write is not rolled back. Resource tracking verifies
open/close balance during sanitizer tests.

File handle I/O and construction are not allowed in contracts, isolated
parallel workers, TCP handlers or scalar C-export libraries. The read-only
open predicate is permitted in contracts. No raw `FILE*`, descriptors,
nonblocking files, asynchronous I/O, native thread sharing, or
filesystem sandbox is exposed. The byte limit controls memory, not wall-clock
time; reads of OS special files may block. File access uses the process's
normal OS permissions.

## Practical example

```sh
python -m rivet build examples/systems/stream_copy.rvt -o stream-copy
./stream-copy input.bin new-output.bin
```

The example copies in 64 KiB chunks, checks each status and reports the
number of bytes copied. It refuses an existing destination. The native
package includes this example; it is not an installer or an atomic copy tool.

## Read-only random access (Alpha 61)

```rivet
let path = bytes_from("input.bin")
let file = file_handle()
if file_open_read(&path, &mut file) == HandleStatus.Ok
    let offset: i64 = 0
    if file_seek(&mut file, 128) == FilePositionStatus.Ok
        say file_tell(&mut file, &mut offset) == FilePositionStatus.Ok
        say offset
        let chunk = buffer(0)
        say file_read(&mut file, &mut chunk, 16) == HandleStatus.Ok
    end
    say file_close(&mut file) == HandleStatus.Ok
end
```

- `file_seek(&mut file, offset)`: absolute nonnegative signed 64-bit byte
  offset, including beyond EOF where the OS supports it. A successful seek
  clears EOF; data is neither written nor allocated by seeking.
- `file_tell(&mut file, &mut offset)`: returns the logical stream position
  (including buffered reads), replacing the i64 output only on success.
- Both return the independent `FilePositionStatus` enum: `Ok`, `Closed`,
  `WrongMode`, `InvalidOffset`, `IoError`. Existing exhaustive
  `HandleStatus` matches remain compatible. Negative offsets are rejected
  before attempting an OS seek on an open read stream. Failed OS seeks do
  not guarantee the stream position is unchanged.
- Read mode only; no sparse output creation, append/update mode or truncate.
  Windows uses the 64-bit CRT position functions, POSIX uses
  `fseeko`/`ftello` with signed 64-bit offsets. Non-seekable streams and
  host offset limits may report errors. A preexisting stream I/O error is
  not cleared silently: close and reopen to recover. All existing borrow,
  ownership and effect restrictions apply.
