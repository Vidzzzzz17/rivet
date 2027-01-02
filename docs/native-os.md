# Native command-line and file capabilities (alpha 7)

The native compiler can build a binary file copier. The resulting platform
executable needs no Python or Rivet runtime.

```sh
python -m rivet build examples/systems/file_copy.rvt -o file_copy
./file_copy input.bin new-output.bin
```

On Windows choose `-o file_copy.exe` and run ` .\file_copy.exe input.bin new-output.bin`.
The program prints the number of bytes copied. It rejects an existing output
path rather than overwriting it.

## Intrinsics

| Expression | Behavior |
| --- | --- |
| `arg_count()` | i64 number of user arguments, excluding executable name |
| `arg_bytes(index)` | owned `bytes` containing the argument, without terminating NUL; checked zero-based index |
| `read_file(&path, limit)` | owned buffer with the exact binary contents, with checked nonnegative i64 limit up to 16 MiB |
| `write_file_new(&path, &data)` | exclusive new binary file creation; returns number written as i64 |

All file paths use owned byte buffers (borrowed read-only at the call site),
1..4096 bytes without embedded NUL. Since Alpha 59, POSIX preserves opaque
path bytes and Windows requires strict UTF-8 (no ASCII control bytes),
converted to UTF-16 for filesystem calls. Since Alpha 60, Windows arguments
are strictly converted from wide CRT arguments to UTF-8, while POSIX
retains the exact argument bytes. File data may contain arbitrary
byte values, including NUL and 0xff. Reads beyond the declared limit fail
rather than truncating, and reads of empty files work at a zero limit.
Allocation, I/O and open failures trap with a source line. A write failure
may leave a partial newly created file; previous files are never overwritten
by this API. File I/O uses subprocess-independent C runtime library calls.

OS operations cannot run within native contracts. They use the permissions of
the running process and are not sandboxed. A program may open files chosen by
its arguments; the caller is responsible for the paths. There is not yet
recursive directory traversal, subprocesses, asynchronous I/O, foreign
pointers or general OS system call access.

Alpha 12 adds [recoverable file read/write and bounded IPv4 TCP exchange](native-io.md).
Alpha 28 adds [scoped TCP listeners with native handlers](native-io.md#alpha-28-scoped-tcp-listeners).
For recoverable copy errors and explicit process exit statuses, see [native enums](native-enums.md). The earlier trapping APIs retain their error semantics.

## Shared atomic concurrency (Alpha 43)

See [native atomic cells and scoped workers](native-atomics.md). Rivet can share an explicit atomic i64 cell with two joined native workers; general shared mutable data and detached threads remain unsupported.

## Ordered parallel mapping (Alpha 44)

See [native parallel map](native-parallel-map.md) for bounded pure-worker computation over shared i64 vectors and slices.

## Explicit native hostname resolution (Alpha 45)

See [native resolver](native-resolver.md) for separate synchronous hostname resolution before a numeric TCP connection.

## Native clocks and blocking sleep (Alpha 55)

All values are checked i64 milliseconds. No Python runtime, network or
external library is required.

| Expression | Behavior |
| --- | --- |
| `monotonic_ms()` | Nonnegative monotonic OS timestamp with an arbitrary origin; subtract samples for elapsed durations. |
| `unix_time_ms()` | Signed wall-clock milliseconds relative to 1970-01-01 UTC; wall-clock adjustments can change it in either direction. |
| `sleep_ms(duration)` | Block the calling thread for the requested measured monotonic interval and return measured elapsed milliseconds; 0 returns exactly 0. |

```rivet
let start=monotonic_ms()
let elapsed=sleep_ms(20)
say elapsed>=20
say monotonic_ms()-start>=elapsed
say unix_time_ms()>0
```

The monotonic clock is shared with native socket deadline logic. Windows uses
GetTickCount64 and system FILETIME; POSIX uses CLOCK_MONOTONIC,
CLOCK_REALTIME and nanosleep. Clock resolution and scheduler latency vary
by platform; integer milliseconds do not imply millisecond-accurate
scheduling. Sleep accepts 0 through 60000 milliseconds inclusive, checks
invalid durations before waiting, and recomputes the remaining interval
after wake/interruption instead of restarting a full delay. Scheduling or
suspend can extend a delay; this is not a real-time or cancellable API.
OS clock failures and unrepresentable timestamps trap. These operations are
forbidden in native contracts, restricted library exports, pure workers and
the bounded scoped TCP handler call graph. Async timers, cancellation,
calendar formatting and timezone conversion remain future work.

## Bounded process environment reads (Alpha 56)

`env_read(&name, &mut output, limit)` reads one explicitly named process
environment variable, not the environment table. Names are 1–255 ASCII
identifier characters (letters, underscore, then digits allowed); limit is
an i64 from zero through 16 MiB. Returns `EnvStatus.Ok`, `Missing`,
`InvalidName`, `InvalidLimit`, `TooLarge`, or `ReadError`. Absent or
oversize values never replace the caller's original bytes. An existing
empty value is a successful zero-length result. No truncation.

```rivet
let key=bytes_from("APP_MODE")
let output=buffer(0)
if env_read(&key,&mut output,64)==EnvStatus.Ok
    say_utf8(&output)
end
```

POSIX returns native environment bytes; Windows reads UTF-16 with the
wide process API and strictly encodes UTF-8. Lookup case behavior follows
the host OS. Invalid Windows UTF-16 returns ReadError. Windows scratch
storage is bounded by both the requested size and the 32768 UTF-16 unit
limit; allocation failure traps. POSIX callers must not concurrently
mutate the process environment through trusted C code. No setter,
enumeration, secret discovery, persistence or network transmission is
provided. These effects are prohibited in contracts, pure workers,
restricted C libraries and scoped TCP handlers. Values are untrusted
configuration data; applications decide which names to read and whether
to display or use them.

Windows API references: [GetEnvironmentVariableW](https://learn.microsoft.com/windows/win32/api/processenv/nf-processenv-getenvironmentvariablew)
and [WideCharToMultiByte](https://learn.microsoft.com/windows/win32/api/stringapiset/nf-stringapiset-widechartomultibyte).

## Read-only path metadata (Alpha 57)

`path_info(&path,&mut size)` accepts a borrowed bytes path (1–4096 non-NUL bytes,
with platform encoding as above) and an exclusive i64 output borrow.
It queries host metadata without opening or reading file contents.

```rivet
let path=bytes_from("report.txt")
let size=0
if path_info(&path,&mut size)==PathStatus.RegularFile
    say size
end
```

A regular file returns `PathStatus.RegularFile` and writes its logical size
in bytes, including empty and sparse files. `Directory`, `Other`,
`Missing`, `InvalidPath`, `MetadataError` and `Overflow` leave the
output unchanged. POSIX uses lstat; Windows uses GetFileAttributesExW.
An explicitly named final symlink/reparse point is classified as Other
where the OS reports it as such (including dangling POSIX links). Parent
components, trailing separators and OS path normalization are resolved
by the host. This is a snapshot, not a capability or authorization check:
paths can change immediately afterwards. No sandbox, link-safe file open, directory enumeration, or filesystem
mutation is implied by metadata alone. Contracts, restricted C libraries, pure workers and scoped
TCP handlers reject the effect. Metadata errors are recoverable, including
unrepresentable sizes; no truncation or fallback to reading file contents.

## Bounded directory listing (Alpha 58)

`dir_list(&path,&mut output,limit)` reads only immediate child basenames,
not file contents, and returns `DirStatus`. A successful output is a byte
buffer of NUL-terminated names, in host enumeration order, excluding
`.` and `..`. No sorting, recursion, filtering, or implicit traversal of
listed child entries. Dotfiles and directories are included. Empty
directories yield zero bytes. To decode, scan for zero bytes; a filename
can contain a newline. POSIX preserves native bytes (which may not be
UTF-8 on filesystems that allow arbitrary bytes; others reject such names
at creation); Windows encodes each UTF-16 name as strict UTF-8.

```rivet
let path=bytes_from(".")
let names=buffer(0)
if dir_list(&path,&mut names,16384)==DirStatus.Ok
    say len(names)
end
```

Paths use the same 1–4096-byte platform encoding as native file I/O.
Windows rejects wildcards and bare drive-relative names like `C:`. Limit is
0–16 MiB, including every name's NUL terminator. Scratch allocation is
bounded by the limit; allocation failure traps. `Ok` commits the full
listing; `InvalidPath`, `InvalidLimit`, `OpenError`, `ReadError`,
`TooLarge`, `EncodingError`, and `CloseError` preserve the previous
output, with handles closed on every normal return path. No partial
results or silent truncation. Uses POSIX opendir/readdir/closedir and
Windows FindFirstFileW/FindNextFileW/FindClose. Results can change while
enumerating; this is not an atomic snapshot or a link-safe filesystem
sandbox. Host path resolution may follow links, and the OS can block on
slow filesystems. The API does not enforce a time deadline, identify entry
types, or provide recursive walking. Callers must treat names as untrusted
data. The native checker forbids this effect in contracts, pure workers,
restricted C libraries and scoped TCP handlers.

## Native path interoperability (Alpha 59)

A filename returned by `dir_list` can be used without lossy re-encoding in
`path_info`, `read_file`, `try_read_file`, `write_file_new`,
`try_write_file_new`, `copy_file_new` and persistent file opens. Build the
path from the parent, a separator and the exact NUL-delimited basename.

```rivet
let parent=bytes_from("資料")
let names=buffer(0)
if dir_list(&parent,&mut names,65536)==DirStatus.Ok
    let start=0
    for i in 0..len(names)
        if names[i]==u8(0)
            let path=slice_bytes(&parent,0,len(parent))
            let slash=bytes_from("/")
            let name=slice_bytes(&names,start,i)
            append_bytes(&mut path,&slash)
            append_bytes(&mut path,&name)
            let size=0
            if path_info(&path,&mut size)==PathStatus.RegularFile
                say size
            end
            start=i+1
        end
    end
end
```

POSIX copies raw non-NUL bytes into a bounded C path, including byte sequences
that are not UTF-8 where the filesystem permits them. Windows uses
MultiByteToWideChar with MB_ERR_INVALID_CHARS and wide path operations;
invalid UTF-8 and ASCII control bytes are rejected. Exclusive output creation
uses the wide CRT open with create/exclusive flags, never truncating existing
paths. OS path-length limits, normalization, permissions, links and special
files still apply. Not a filesystem sandbox, automatic long-path support,
or universal filename encoding conversion. Since Alpha 60, native
Windows argument reads use wide CRT arguments, so CLI file tools also
accept Unicode paths. Read failures remain transactional; failed writes
may leave partial newly created files.


## Native Unicode command-line arguments (Alpha 60)

Programs that use `arg_count()` or `arg_bytes(index)` compile on Windows
with a wide CRT entry point, preserving the host CRT's argument boundaries,
including empty arguments, whitespace, quotes and backslashes. The executable
name is still excluded from the count and indexing. Each `arg_bytes` read
creates an independent owned buffer of strict UTF-8 (no terminating NUL);
ill-formed UTF-16 traps when the argument is read. POSIX retains raw bytes
without decoding, so non-UTF-8 arguments remain possible. Each result is
bounded to 16 MiB, subject to the platform's process argument limits.

Use the native compiler as usual:

```powershell
rivet build examples/systems/copy_cli.rvt -o copy.exe
.\copy.exe "資料 input.bin" "新しい output.bin"
```

For manually compiling emitted C using a Windows GNU/MinGW target, add
`-municode` when the emitted source defines `RIVET_ARGS`; with Clang
targeting MSVC pass `-Xlinker /entry:wmainCRTStartup`. Rivet's native build
selects these flags from the compiler target. Programs not using argument
intrinsics retain the ordinary entry point; libraries have no process entry.
The OS and invoking shell still determine which arguments reach the process.

## Bounded native operating-system entropy (Alpha 62)

```rivet
let token = buffer(0)
let status = random_bytes(&mut token, 32)
if status == RandomStatus.Ok
    say len(token)
end
```

`random_bytes(&mut output, count)` fills a new independent owned byte buffer
of exactly the requested count (0–65,536 inclusive). Returns
`RandomStatus.Ok`, `InvalidLimit` or `SourceError`. Invalid counts and
OS entropy failures leave the previous output intact; success replaces it.
Zero replaces the output with an empty buffer without requesting entropy.
Allocation failure follows the existing native allocation trap behavior.

Windows uses BCryptGenRandom with the system-preferred provider; Linux
and macOS use getentropy in chunks of at most 256 bytes. A failed chunk
discards the entire temporary result. No clock, process PRNG, or weaker
fallback is used. Windows native builds link bcrypt only when required;
when compiling raw emitted C with `RIVET_RANDOM` on Windows, add
`-lbcrypt` to the GCC-compatible compiler command. Supported hosts are
Windows, Linux and macOS; other native hosts do not compile this operation.

Always inspect the returned status before treating the bytes as new random
material. The OS provider controls its entropy and may block, particularly
during early initialization. This operation does not provide a deadline,
secret-memory zeroization, key custody, cryptographic protocol or independent
cryptographic certification. It is an explicit OS effect, not allowed in
contracts, isolated workers, TCP handlers or scalar C ABI exports. Active
incompatible loans prevent output replacement.

## Native child processes (Alpha 69)

```rivet
let executable=arg_bytes(0)
let arguments:Vec[bytes]=vec()
let argument=bytes_from("a literal argument")
push(&mut arguments,move(argument))
let exit_code=-1
let status=process_run(&executable,&arguments,5000,&mut exit_code)
if status==ProcessStatus.Ok
    say exit_code
end
```

`process_run(&path,&arguments,timeout_ms,&mut exit_code)` runs one
explicit executable, waits and reports `ProcessStatus`. It does not use
a shell or search PATH. The absolute path is a POSIX path beginning with
slash, or a drive-rooted Windows path ending in .exe. Up to 32 extra
arguments of at most 512 bytes each may be supplied. Embedded NULs are
invalid. Windows argument encoding is strict UTF-8, converted to UTF-16
and quoted for the standard C runtime argv convention. POSIX arguments
are opaque bytes. Arguments are never treated as shell expressions.

On normal exit, `Ok` updates the exit code. `InvalidPath`, `InvalidArgs`,
`InvalidTimeout`, `SpawnError`, `Timeout`, `Signaled`, `ControlError`
or `Unsupported` leave the output unchanged. Timeout is 1–60,000 ms;
termination and reaping concern the direct child, not descendants. The
OS launch/cleanup operations are not hard real-time guarantees, and a
control error may indicate that termination could not be confirmed.
Exit codes are OS-specific (POSIX 0–255, Windows DWORD).

The child inherits environment and working directory. POSIX stdio is
redirected to /dev/null and other descriptors are closed using glibc
2.34+ close-from actions or macOS close-on-exec-default spawn attributes.
Windows uses CreateProcessW with handle inheritance disabled and no
new console window. Output capture and custom environment, working
directory, async handles, process-tree containment and sandboxing are
not provided. Use only a trusted executable; the child runs with the
caller's OS privileges. Unsupported POSIX configurations fail closed
rather than spawning with unintended descriptor inheritance. Direct
process execution is excluded from contracts, parallel workers,
TCP handlers and C ABI exports.

Platform references: [CreateProcessW](https://learn.microsoft.com/windows/win32/api/processthreadsapi/nf-processthreadsapi-createprocessw), [glibc 2.34 close-from spawn action](https://sourceware.org/pipermail/glibc-cvs/2021q3/073654.html).

## Owned child process handles (Alpha 72)

Unlike the synchronous `process_run`, an owned process handle can start
a direct child, return to Rivet, and later poll or wait for its completion.

```rivet
let executable=arg_bytes(0)
let arguments:Vec[bytes]=vec()
let child=process_handle()
let code=-1
if process_start(&mut child,&executable,&arguments)==ProcessState.Ok
    let status=process_wait(&mut child,100,&mut code)
    if status==ProcessState.Timeout
        process_terminate(&mut child)
    end
end
```

- `process_handle()` constructs a closed, uniquely owned descriptor.
- `process_start(&mut child,&path,&arguments)`: returns Ok on a successful
  direct launch, AlreadyOpen if already holding a child, or an explicit
  validation/spawn/control status without starting an unrelated process.
- `process_poll(&mut child,&mut code)`: returns Running if not yet finished.
- `process_wait(&mut child,timeout_ms,&mut code)`: timeout 0 is a poll;
  positive 1–60,000 ms waits, returning Timeout if still running. Unlike
  `process_run`, timeout does not terminate the child. Ok writes the
  observed OS exit code and closes the handle. POSIX Signaled reaps and
  closes without writing an exit code. Other non-Ok outcomes leave code
  unchanged.
- `process_is_open(&child)`: whether the descriptor still owns a child;
  this is not a liveness probe and an exited but unreaped child is open.
- `process_terminate(&mut child)`: confirms direct-child termination
  and reaping/closure, returning Ok or a control error; Closed if empty.
  If an outside reaper has invalidated a PID, the descriptor is cleared
  and no signal is sent to a potentially reused PID.

Moving transfers the descriptor; dropping an open one attempts termination
and cleanup, trapping if ownership cannot be safely resolved. No detached
processes or untracked child handles are provided. A timed wait can exceed
its nominal budget because of OS scheduling; termination and reaping are
not hard real-time. These operations share the direct, bounded, no-shell
launch rules, privilege and environment limitations of `process_run`.
Children's descendants are not managed, no output capture or sandbox
is implied, and external C code must not reap a Rivet-owned child.
Handle operations are excluded from contracts, isolated workers,
TCP handlers and C ABI exports. A handle cannot be embedded in a
vector, record or enum.
