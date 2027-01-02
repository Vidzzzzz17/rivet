# Native enums and recoverable errors (alpha 10)

Native enums are named, copyable types with 1–64 distinct variants. Variants may be payload-free or carry one explicitly typed copyable value.
They can be stored in record fields, passed to and returned from functions,
borrowed, assigned and compared for equality with the same enum type. Payload-free enum equality is supported; payload-bearing enums use pattern matching, not structural equality. They
cannot be cast to integers or constructed from arbitrary numbers.

```rivet
enum State
    Idle
    Running
end

fn code(state: State): i64
    match state
        case State.Idle
            return 0
        case State.Running
            return 1
    end
end

say code(State.Running)
```

`match` evaluates the scrutinee exactly once and requires exactly one arm for
each variant of that enum. Missing variants, duplicates and variants of another
enum are compile-time errors. Arms have lexical scopes. Ownership transfer is
checked conservatively across all arms; a buffer possibly moved on any arm
cannot subsequently be read. Loop break/continue continue to refer to the
enclosing loop. Enums and records must precede functions and executable
statements. Enums can be imported through existing native module syntax.

This is a native-only feature: the legacy VM and interpreter do not implement
enums or match. Generic sum data type declarations, recursive layouts, owned
heap payloads, persistent references and nested destructuring remain future work. Exhaustiveness is a static compiler check, not
a formal proof of the generated C or machine code.

## Value-carrying variants

```rivet
enum Outcome
    Ok(i64)
    Error(str)
    Missing
end

fn value(item:Outcome):i64
    match item
        case Outcome.Ok(number)
            return number
        case Outcome.Error(_)
            return -1
        case Outcome.Missing
            return 0
    end
end
say value(Outcome.Ok(42))
```

A payload constructor requires exactly the declared type. A payload arm
binds its copyable value to a fresh lexical name, or uses `_` to discard it.
The emitter checks the tag before accessing the active union member.
Previously declared value records, enums, scalar arrays and static strings
can be payloads. Heap buffers and references cannot be payloads yet; recursive
layouts are forbidden and values are bounded conservatively to 16 KiB.
A matching arm is required for every variant, regardless of whether its
payload is used. Payload values can be returned, copied in records,
imported and passed to generic functions. Multiple or nested patterns,
arbitrary guards, generic data type declarations and structural comparison
are not implemented.

## Recoverable file copy

`copy_file_new(&input, &output, limit)` returns a built-in `FileStatus` enum
rather than trapping for expected file errors. Both paths use shared byte-buffer
borrows. The limit is 0–16 MiB. The entire bounded file is read before any
destination is created. Existing destinations are not overwritten. A failed
write can leave a partial newly created destination; the caller may decide
how to handle it. Allocation failure and invalid ownership still trap.

| FileStatus variant | Meaning | Example CLI exit code |
| --- | --- | --- |
| Ok | Complete binary copy | 0 |
| InvalidPath | Invalid 1–4096-byte platform path | 3 |
| InvalidLimit | Outside the supported length range | 4 |
| InputOpen | Cannot open input | 5 |
| ReadError | Read/close failed | 6 |
| TooLarge | Input exceeded the limit | 7 |
| OutputCreate | Exclusive output creation failed (including existing output) | 8 |
| WriteError | Write/close failed | 9 |

The original `read_file` and `write_file_new` intrinsics retain their trapping
semantics. `exit_status(code)` is a standalone native entry-program statement
(not a function or expression); it accepts i64 values 0–125, cleans live owned
buffers, flushes stdout, and returns that process status. Out-of-range codes trap.
The example uses exit code 2 for incorrect argument count.

## Windows quickstart

1. Install Python 3.9+ and GCC or Clang (a GCC-compatible compiler on PATH).
   Verify `python --version` and `gcc --version` or `clang --version`.
2. Obtain the source from the [canonical Rivet repository](https://github.com/Vidzzzzz17/rivet).
   In a PowerShell terminal opened at the repository root:

```powershell
python -m rivet build examples/systems/copy_cli.rvt -o rivet-copy.exe
[IO.File]::WriteAllBytes("$PWD/input.bin", [byte[]](0, 1, 127, 255))
.\rivet-copy.exe input.bin new-output.bin
$LASTEXITCODE
Get-FileHash input.bin
Get-FileHash new-output.bin
```

Use a fresh output filename, including the executable path. The two hashes
should match; repeating the copy to the existing path returns 8 without
replacing it. Python and the compiler are required to build, not to run the
resulting executable; platform C runtime libraries may still be required.
Use disposable files. The API is not sandboxed and currently supports only
bounded paths and in-memory copies. POSIX accepts non-NUL native bytes; Windows accepts strict UTF-8 without ASCII controls.
