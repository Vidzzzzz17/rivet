# Experimental native compiler

The native backend parses existing Rivet syntax and emits portable C11 with
explicit checked arithmetic and runtime contracts. GCC or Clang compiles the C
into a standalone host executable. The Python interpreter is needed at build
time, not by the resulting executable. System C runtime libraries may be needed.

```sh
python -m rivet build examples/native.rvt -o example
./example
python -m rivet emit-c examples/native.rvt
```

On Windows, use `-o example.exe` and run `.\example.exe`. With no `-o`, the
default suffix is `.native` on Unix and `.exe` on Windows. The output path
must not already exist. `--cc` chooses a locally installed GCC-compatible
compiler. Rivet never downloads or silently installs one. Manually compiling
emitted C with `RIVET_ARGS` on Windows requires the wide CRT entry-point
flags described in [native command-line arguments](native-os.md#native-unicode-command-line-arguments-alpha-60).

## Implemented native systems subset

- Checked i16/u16/i32/u32 arithmetic; bounded recursion and forward calls; isolated structured parallel pairs; resizable owned bytes with UTF-8 validation. See [native systems runtime](native-runtime.md).

- Immutable, static-lifetime UTF-8 strings (`str`) with byte indexing, checked code-point boundary slicing, length, equality and output. Owned byte copies and bounded `copy_into` use the existing borrow checker. See [native strings and slices](native-strings.md).

- Explicit native generic functions (1–4 named type parameters), specialized ahead of time and rechecked with concrete types. No runtime dispatch. See [native generics](native-generics.md).

- [Move-only records with owned fields](native-owned-records.md), explicit transfers and recursive cleanup.
- Named enums with optional single copyable or owned payload and lexical pattern binding and exhaustive `match` with same-type equality, lexical branch ownership and imported enums. Recoverable `copy_file_new` returns a typed `FileStatus`, and `exit_status` returns a checked native exit code. See [native enums and Windows CLI](native-enums.md).

- Scalars: `i64`, `i16`, `i32`, `u8`, `u16`, `u32`, `bool`, `f64`. Explicit parameter, return and local type
  annotations plus inferred locals. Unannotated functions retain i64 parameters
  and return values. No implicit numeric conversion; `u8(x)` checks 0..255 and
  `i64(x)` widens a byte.
- [Trusted C imports](native-foreign.md): explicit local adapter linking, checked boolean/f64 results and [borrowed byte spans](native-foreign-bytes.md). Foreign code must be trusted.
- [Checked finite binary64 numerics](native-numerics.md): explicit conversions, scientific literals, arithmetic, comparisons, 22 native math operations and checked scalar ABI exports.
- Checked integer arithmetic (`+`, `-`, `*`, `%`), `idiv(x,y)` for
  signed integer division toward zero, comparisons, and short-circuit boolean
  operators. Byte operations `bit_and`, `bit_or`, `bit_xor`, `bit_not`,
  `shl`, `shr` use checked shift counts and checked left-shift overflow.
- Fixed scalar arrays, `[u8; 4]`, `[i64; 4]`, `[bool; 4]`, with
  checked bounds, `len()`, value copies, typed parameters/returns and indexed
  compound assignment. Length 1..1024. Negative indices are rejected natively.
- Named value records: `struct Name`, `field name: type`, `end`.
  Positional constructors, nested earlier-defined records, fixed arrays in
  fields, checked field assignment and field access; no aliasing from copies.
- `let`, assignment and compound assignment preserve types; no shadowing.
  `if` / `elif` / `else`, `while`, `for i in start..end` (exclusive),
  `break`, `continue`, scalar `say`.
- Checked call-scoped borrowing: `&T` shared and `&mut T` exclusive
  parameters; direct or projected arguments such as `&value`, `&mut value.field` and `&mut vector[i]`. No general reference storage or overlapping mutable loans; input-derived reference returns are supported with explicit `from input` relationships and lexical bindings; input-derived slice returns retain optional explicit origins (see [native views](native-views.md#alpha-29-explicit-returned-slice-origin)). A mutable
  parameter may reborrow; shared parameters are read-only. Borrows expire
  on return from the call. See [borrowing rules](native-borrows.md).
- Scoped owned heap byte buffers: `let data: bytes = buffer(n)`; checked
  dynamic length (0..16 MiB), zero initialization, checked indexing and
  automatic scope cleanup on normal exits, return, break and continue.
  Whole-buffer shared/exclusive loans and explicit `move(owner)` transfers
  are supported, including owned parameters and returns. Implicit copies,
  reassignment and reference escape are rejected. Owned buffer fields are supported by move-only records. See
  [heap buffer rules](native-heap.md).
- Statically typed functions (records first, then functions, then statements).
  Each function returns a value on all syntactic paths or diverges; concrete
  functions support forward calls and recursion bounded to 64 active calls per thread. `requires` and `ensures` check conditions at runtime,
  including `result` and entry-value `old(parameter)`. Pure native intrinsics
  are permitted in contracts; I/O and user functions are not.
- Project-local native modules: namespace imports and explicit `from` imports,
  qualified record types/functions, bounded source graph, cycle and path-escape
  rejection. See [native modules](native-modules.md).
- Native command-line bytes and checked binary file operations: `arg_count()`,
  `arg_bytes(index)`, `read_file(&path,limit)`, `write_file_new(&path,&data)`.
  Windows uses strict UTF-8 from wide CRT arguments; POSIX retains raw bytes.
  See [native OS capabilities](native-os.md). Bounded native TCP clients and scoped callback-based listening servers are documented in [recoverable native I/O](native-io.md).
- Binary standard streams: `read_byte()` returns i64 0..255 or -1 on EOF,
  `write_byte(u8)` writes one byte and returns i64 0. Windows binary mode is
  enabled for whichever stream is used. I/O errors are checked.

```rivet
struct Header
    field kind: u8
    field length: i64
end

fn valid(header: Header): bool
    ensures result == (header.length >= 0)
    return header.length >= 0
end

let header: Header = Header(u8(1), 4)
say valid(header)
```

Try the actual systems examples without the VM:

```sh
python -m rivet native-check examples/systems/packet.rvt
python -m rivet build examples/systems/packet.rvt -o packet
./packet
python -m rivet build examples/systems/record.rvt -o record
./record
python -m rivet build examples/systems/borrows.rvt -o borrows
./borrows
python -m rivet build examples/systems/heap.rvt -o heap
./heap
python -m rivet build examples/systems/moves.rvt -o moves
./moves
python -m rivet build examples/systems/project/main.rvt -o project
./project
python -m rivet build examples/systems/file_copy.rvt -o file_copy
python -m rivet build examples/systems/byte_filter.rvt -o filter
```

The byte filter reads binary stdin and writes inverted bytes to stdout. Use
binary-safe piping or redirection supported by your shell. Typed syntax and
record fields are native-only; the VM rejects those annotations rather than
silently ignoring them. See [native type semantics](native-types.md).

Native integer `/` (use `idiv` or explicit f64 conversion), arbitrary heap allocation beyond supported owned types, persistent references,
general lifetime inference and persistent/conditional relocation, arbitrary pointers, record methods/invariants, arrays of records,
dynamic imports, exceptions, closures, recursive generic specialization, default/rest parameters and the
dynamic standard library are not available natively. The normal VM and
interpreter remain available. There is no automatic fallback.

## Trust and limitations

Generated programs are not sandboxed. The backend and C toolchain are trusted,
and the compiler is **not formally verified**. The current language's advisory
flow checker does not remove any native runtime checks. The VM supports
arbitrary-precision integers, whereas native code deliberately traps at the
signed 64-bit boundary. The current backend is an initial foundation, not a
drop-in Rust replacement or a claim of performance relative to Rust.

Use `python -m unittest discover -s tests -v` for differential VM/native
tests, checked-arithmetic failure tests, contract failure tests, type rejection,
CLI build/overwrite behavior, typed arrays/records, and binary stream I/O.

## Microbenchmark

Run `python -m benchmarks.native` from the repository root. It uses a fixed
100,000-iteration checked integer workload, verifies both outputs, and measures
median wall time across three fresh processes (including process startup). Native
compilation time is reported separately. This is a microbenchmark of the VM
versus one optimized native workload, not evidence of Rust or Rattle parity.
