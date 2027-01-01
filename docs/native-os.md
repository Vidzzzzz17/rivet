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
1..4096 bytes of printable ASCII. The runtime rejects embedded NUL, control
bytes and non-ASCII file paths; Unicode paths are future work. Argument byte
encoding follows the platform C runtime. File data may contain arbitrary
byte values, including NUL and 0xff. Reads beyond the declared limit fail
rather than truncating, and reads of empty files work at a zero limit.
Allocation, I/O and open failures trap with a source line. A write failure
may leave a partial newly created file; previous files are never overwritten
by this API. File I/O uses subprocess-independent C runtime library calls.

OS operations cannot run within native contracts. They use the permissions of
the running process and are not sandboxed. A program may open files chosen by
its arguments; the caller is responsible for the paths. There is not yet
directory traversal, arbitrary file handles, general networking, subprocesses,
asynchronous I/O, foreign pointers or general OS system call access.

Alpha 12 adds [recoverable file read/write and bounded IPv4 TCP exchange](native-io.md).
Alpha 28 adds [scoped TCP listeners with native handlers](native-io.md#alpha-28-scoped-tcp-listeners).
For recoverable copy errors and explicit process exit statuses, see [native enums](native-enums.md). The earlier trapping APIs above remain unchanged.

## Shared atomic concurrency (Alpha 43)

See [native atomic cells and scoped workers](native-atomics.md). Rivet can share an explicit atomic i64 cell with two joined native workers; general shared mutable data and detached threads remain unsupported.

## Ordered parallel mapping (Alpha 44)

See [native parallel map](native-parallel-map.md) for bounded pure-worker computation over shared i64 vectors and slices.

## Explicit native hostname resolution (Alpha 45)

See [native resolver](native-resolver.md) for separate synchronous hostname resolution before a numeric TCP connection.
