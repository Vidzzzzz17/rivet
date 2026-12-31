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
compiler. Rivet never downloads or silently installs one.

## Supported subset

- Checked, signed 64-bit integer arithmetic (`+`, `-`, `*`, `%`), boolean
  values, comparisons and short-circuit boolean operators. The remainder uses
  the same floor semantics as the VM. Overflow and modulo by zero stop the
  program with a nonzero exit code and source line.
- `let`, assignment and compound assignment preserve each variable's inferred
  type. Local variables cannot shadow other bindings.
- `if` / `elif` / `else`, `while`, `break`, `continue`, and `say`.
  Conditions must be boolean, not arbitrary truthy values.
- Top-level functions before script statements, integer parameters and returns,
  no recursion or forward calls, no globals captured by functions. Each
  function must return an integer on all syntactic paths (or diverge).
- `requires` and `ensures` conditions over supported expressions, including
  `result` and `old(parameter)`. Contracts cannot call functions; `old`
  captures entry values. Checks are always emitted, even with optimization.

Strings, floats, division (the VM returns a float), arrays, maps, structs,
imports, exceptions, closures, recursive functions, default/rest parameters
and the dynamic standard library are not yet available natively. The normal
VM and interpreter remain unchanged. Unsupported syntax produces a diagnostic;
there is no automatic fallback.

## Trust and limitations

Generated programs are not sandboxed. The backend and C toolchain are trusted,
and the compiler is **not formally verified**. The current language's advisory
flow checker does not remove any native runtime checks. The VM supports
arbitrary-precision integers, whereas native code deliberately traps at the
signed 64-bit boundary. The current backend is an initial foundation, not a
drop-in Rust replacement or a claim of performance relative to Rust.

Use `python -m unittest discover -s tests -v` for differential VM/native
tests, checked-arithmetic failure tests, contract failure tests, type rejection,
and CLI build/overwrite behavior.

## Microbenchmark

Run `python -m benchmarks.native` from the repository root. It uses a fixed
100,000-iteration checked integer workload, verifies both outputs, and measures
median wall time across three fresh processes (including process startup). Native
compilation time is reported separately. This is a microbenchmark of the VM
versus one optimized native workload, not evidence of Rust or Rattle parity.
