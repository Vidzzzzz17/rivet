# Native systems runtime (alpha 10)

## Concrete functions and recursion

All declared concrete function signatures are collected before function
bodies are emitted. The native backend supports forward calls, mutual
recursion and ordinary recursive calls, including owned arguments and
returns checked under the existing move rules. Types still need to be
declared before functions. Native call depth is checked per OS thread
and bounded to 64 active generated calls. The platform C stack remains
finite and large frames can exhaust it; this is not a whole-program
stack-size proof.

```rivet
fn sum(n:i64):i64
    requires n>=0
    if n==0
        return 0
    end
    return n+sum(n-1)
end
say sum(10)
```

Recursive generic template specialization and forward generic calls
remain unsupported. All earlier runtime contracts and arithmetic checks
remain active.

## Integer widths

The native subset adds `i16`, `u16`, `i32` and `u32` to existing
`i64` and `u8`. Each requires explicit typed construction or conversion,
e.g., `i32(123)`. Arithmetic, typed integer division with `idiv`, comparisons,
unary negation, arrays, record fields and generic specialization support
these widths. Mixed-width arithmetic is rejected; explicitly convert values.
Narrowing and signed/unsigned range overflow trap. Wider intermediates are
checked before narrowing; no signed overflow is relied upon. Bitwise
intrinsics are still restricted to u8.

## Structured parallel work

```rivet
fn work(n:i64):i64
    return n*n
end
let answers=parallel_pair(work,3,work,4)
say answers[0]
say answers[1]
```

`parallel_pair(fnA,argA,fnB,argB)` starts one OS worker thread to execute
fnA and runs fnB on the calling thread. It joins the worker before returning
a fixed `[i64;2]` result in input order. Windows uses a CRT thread;
Linux/macOS use pthreads. Both functions must be declared concrete
`fn(i64):i64` values named directly at the call site. Their whole static call
graphs are checked to reject reference/owned heap parameters or results,
heap operations, filesystem/stream I/O, nested parallel calls and other
effects. Immutable scalar/record/array/string computation and checked
contracts are supported. No detached threads, shared mutable data, atomics,
task cancellation, async I/O or general message channels yet. A failed
worker contract/arithmetic trap terminates the process, not just the worker.
A nonterminating computation may block the join.

`worker_lane()` returns 1 in the spawned worker and 0 in the calling
thread; it provides an observable test of real execution lanes, not an OS
thread identifier. Native compilation automatically links pthread support
on Unix when needed. For emitted C compiled manually, use `-pthread` on
Unix if the code defines RIVET_THREADS.

## Resizable owned byte memory

```rivet
let text=bytes_from("Hello")
let suffix=bytes_from(", world")
append_bytes(&mut text,&suffix)
say is_utf8(&text)
say_utf8(&text)
resize(&mut text,5)
say_utf8(&text)
```

- `resize(&mut buffer,new_length)` changes logical length (0–16 MiB),
  preserves the existing prefix, and zero-initializes new logical bytes.
- `append_bytes(&mut dest,&source)` appends an independent shared source
  buffer and returns the new length. Same-owner mutable/shared aliases
  are prohibited. No capacity or amortized growth guarantee is made.
- `is_utf8(&buffer)` checks all bytes for valid UTF-8, rejecting overlong,
  truncated, surrogate and out-of-range code points.
- `say_utf8(&buffer)` validates before writing any text, prints exact UTF-8
  bytes with a newline, and returns the byte count. Invalid data traps.

These operations preserve unique heap ownership and call-scoped borrowing.
Reallocation cannot occur while an overlapping loan is active. Indexed stores recheck current bounds after RHS calls that may resize a buffer. A dynamic
text buffer is still owned `bytes`, not a new dynamic `str` type; no
persistent heap-backed string views are returned.

## Benchmark

```sh
python -m benchmarks.compare --size 1048576 --runs 5
```

The harness generates one binary file and independently computes its
weighted checksum in Python. Rivet, C and Rust (if installed) compile with
optimization level 2, check the same bounded payload and must return that
exact checksum before timings are accepted. Each sample includes a new
process and reading the file. It reports build times, median execution
times and compiler versions; missing Rust is explicitly null. Use
`--require-rust` to require an existing Rust compiler. Nothing is downloaded.
This single workload is not evidence of general language superiority.
The C implementation uses a known bounded byte term and checked addition;
Rust uses checked integer operations and a bounded file read.

Remaining limitations include generic data type declarations, richer
destructuring, owned heap enum payloads, general lifetimes, arbitrary allocation, networking/process
interfaces, FFI, a larger standard library, native optimizing IR/backend,
general proof coverage, registry dependencies, debugger and signed public
installers. The independent certificate checker does not verify native
binary execution.

## Preview distribution

```sh
python -m scripts.package_preview --output dist --offline
```

Use `--offline` when the build tools are already installed; omit it to let
pip use its normal build isolation. The output directory must be new. The
script emits one compiler wheel, seven native executables (parallel, copy
CLI, recoverable file, TCP client, generic data, vectors and bulk vectors), a checked scalar shared library and C header, a size/SHA-256 manifest and SHA256SUMS. It executes the packaged
parallel demo before recording hashes. GitHub Actions produces these
unsigned preview artifacts on Windows, Linux and macOS. The compiler wheel
requires Python and installed C tooling to build new executables; the built
native demos do not require Python. This is a preview, not a signed installer
or a bit-for-bit native binary reproducibility guarantee.
