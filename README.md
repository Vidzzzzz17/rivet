<div align="center">
  <img src="website/assets/rivet-logo.png" alt="Rivet" width="250" />
  <h1>Rivet</h1>
  <p><strong>Easier than Python, fastened by proof.</strong></p>
  <p>A readable, contract-oriented systems programming language by Vidit Sharma.</p>

  [![Rivet CI](https://github.com/Vidzzzzz17/rivet/actions/workflows/ci.yml/badge.svg)](https://github.com/Vidzzzzz17/rivet/actions/workflows/ci.yml)
  [![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
  ![Development status](https://img.shields.io/badge/status-experimental%20alpha-orange)
  ![Python](https://img.shields.io/badge/toolchain-Python%203.9%2B-blue)

  [Get started](#get-started) · [Language](#language-at-a-glance) · [Documentation](docs/README.md) · [Benchmarks](#performance-and-verification) · [Contribute](CONTRIBUTING.md)
</div>

## About Rivet

Rivet (`.rvt`) explores readable, Python-inspired syntax alongside compile-time type and ownership checking, checked arithmetic, runtime contracts and native execution. The project has two execution paths: an interpreter and optimizing bytecode VM for the managed language, and a statically checked systems subset that emits C11 and builds real platform executables using GCC or Clang. Native output does not require Python to run.

**Status: experimental development preview (1.2 alpha).** Rivet is not yet a production-ready replacement for Rust or other established systems languages. The native and managed subsets differ; not every feature works in both. The [release-readiness audit](docs/release-readiness.md) and [completion plan](docs/completion-plan.md) distinguish working features from open gaps.

- Current package version: [`pyproject.toml`](pyproject.toml)
- Verified build evidence and temporary unsigned preview artifacts: [GitHub Actions](https://github.com/Vidzzzzz17/rivet/actions/workflows/ci.yml). Durable alpha packages (when published): [GitHub Releases](https://github.com/Vidzzzzz17/rivet/releases). See the [Alpha 30 release guide](docs/RELEASE-ALPHA30.md).
- Alpha 29 cross-platform verification: [339 tests per platform, including explicit lifetimes](https://github.com/Vidzzzzz17/rivet/actions/runs/53128041533). This is a pinned historical verification, not a claim about later builds.

## Get started

Prerequisites: **Python 3.9+**. For native builds, also install GCC or Clang (including the required platform SDK and libraries). The compiler has no third-party Python runtime dependencies.

```sh
git clone https://github.com/Vidzzzzz17/rivet.git
cd rivet
python -m rivet --version
python -m rivet run examples/hello.rvt
```

Optional local editable installation:

```sh
python -m pip install -e .
rivet --help
```

### Build a native executable

Save this as `hello.rvt`:

```rivet
fn square[T](x: T): T
    return x * x
end

let number: i64 = 12
say square[i64](number)
```

Then compile and run it:

```sh
python -m rivet native-check hello.rvt
python -m rivet build hello.rvt -o hello
./hello
```

Windows PowerShell: use `-o hello.exe`, then `.\hello.exe`. Expected output is `144`. Choose a new output path; the native compiler rejects output overwrites. See [native compiler documentation](docs/native.md) and [examples](examples/systems/).

### Start a local project

```sh
python -m rivet.project --root myapp init --template module
python -m rivet.project --root myapp check
python -m rivet.project --root myapp status --json
python -m rivet.project --root myapp build
./myapp/build/myapp
```

The two-file template prints `42`. Windows: `.\myapp\build\myapp.exe`. Existing directories are not overwritten. Locked projects are built from exact source snapshots; review and explicitly refresh a stale lock before compiling. [Project workflow guide](docs/native-projects.md).

## Language at a glance

### Managed language: interpreter and bytecode VM

- Expression functions, closures, default and variadic parameters, method chaining, arrays, maps and string interpolation.
- Structs, invariants, `requires` and `ensures` contracts, exception handling and nested `finally` unwinding.
- Modules and standard library facilities: math, file I/O, JSON, time, random, system APIs, regex and HTTP.
- Bytecode compiler, optimizer, disassembler, formatter, REPL, test runner and advisory static checker.

```rivet
fn square(x) = x*x
say square(12)
```

### Native systems subset

| Area | Working capabilities |
| --- | --- |
| Types and computation | Checked integer widths, finite binary64 arithmetic, 22 checked math operations, fixed arrays, structs, enums with payloads and explicit generic specialization. |
| Ownership and memory | Owned heap buffers and vectors, nested owned records and variants, explicit moves, lexical borrows, projected field/index loans, zero-copy slice views and explicit `from input` relationships for multi-input borrowed slice returns. |
| Systems runtime | Scoped native thread pairs, recoverable file I/O, binary streams, UTF-8 validation, bounded IPv4 TCP client and scoped sequential server. |
| Interoperability | Checked scalar C ABI exports and generated C headers; explicitly linked trusted scalar C adapter imports. |
| Toolchain | Native compiler, offline project locks, basic stdio language server, editor grammar, portable C11 emission and explicit optimization levels. |

```rivet
let scores: Vec[i64] = vec()
push(&mut scores, 42)
say scores[0]
```

```rivet
fn tail[T](items: &Slice[T], start: i64): &Slice[T]
    return view(&items, start, len(items))
end

let data = [10, 20, 30]
let part = tail[i64](view(&data, 0, 3), 1)
say part[0]
```

```rivet
let distance: f64 = f64_hypot(3.0, 4.0)
say distance
```

These examples use the native compiler. See [types](docs/native-types.md), [memory and borrowing](docs/native-borrows.md), [views](docs/native-views.md), [numerics](docs/native-numerics.md), [TCP and I/O](docs/native-io.md) and [native ABI](docs/native-abi.md).

### Contracts and proof limitations

Rivet's contracts check program conditions at runtime. The managed static checker reports advisory proof classifications; the independent affine integer certificate checker verifies a narrow explicit-IR model. Neither constitutes whole-compiler or binary verification. Native code is emitted through a trusted C toolchain. Do not run untrusted Rivet source, bytecode or native executables as a sandbox.

## Commands

| Command | Purpose |
| --- | --- |
| `python -m rivet run <file.rvt>` | Run with the managed VM; select the interpreter with `--engine interp`. |
| `python -m rivet compile <file.rvt>` | Compile managed bytecode. |
| `python -m rivet dis <file.rvt>` | Disassemble bytecode. |
| `python -m rivet check --proofs <file.rvt>` | Advisory static checks and proof reports. |
| `python -m rivet native-check <file.rvt>` | Check the typed native subset. |
| `python -m rivet emit-c <file.rvt>` | Emit checked C11 source. |
| `python -m rivet build <file.rvt>` | Build a native executable. |
| `python -m rivet fmt <file.rvt>` | Format source; `--write` applies changes. |
| `python -m rivet test examples` | Run Rivet-language tests. |
| `python -m rivet.project --help` | Local project commands and exact source locks. |
| `python -m rivet.lsp` | Start basic LSP server over stdio. |
| `python -m rivet.proof_certificate --help` | Inspect proof-certificate commands. |
| `python -m rivet` | Interactive REPL. |

## Documentation

The [documentation index](docs/README.md) links the language, memory, tooling, proof, reliability and release guides. The [website source](website/README.md) includes the full static site and rebuild instructions.

## Repository layout

```text
rivet/       Language implementation, native compiler and tools
tests/       Managed/native correctness, regression and sanitizer tests
examples/    Runnable .rvt programs and multi-file projects
benchmarks/  Reproducible, checked comparison workloads
docs/        Language, runtime, architecture and release guidance
editors/     Editor syntax grammar
scripts/     Preview packaging tools
website/     Static project website and pinned reference snapshots
.github/     CI, security analysis, templates and dependency updates
```

See [repository guide](docs/repository.md) for entry points and which changes belong where.

### Explicit borrowed return sources (Alpha 29)

```rivet
fn first(items:&mut Vec[i64], count:i64):&mut Slice[i64] from items
    return view(&mut items,0,count)
end
let items:Vec[i64]=vec()
push(&mut items,21)
if true
    let part=first(&mut items,1)
    part[0]=42
end
say items[0]
```

A returned slice borrows its named input, not local storage. Additional
borrowed arguments remain loaned throughout the call but are released on
return unless they are its declared source. The example prints 42 without
copying elements. See [explicit lifetime rules](docs/native-views.md#alpha-29-explicit-returned-slice-origin).

### User-defined static traits (Alpha 32)

Declare typed interfaces, bind concrete implementations and constrain generic
parameters with a trait. Static dispatch is lowered to an ordinary checked
native function call, without virtual tables or runtime dispatch. See
[native traits](docs/native-traits.md) for real examples and current limits.

### Native generic type families (Alpha 31)

```rivet
fn double[T: Number](x: T): T = x + x
say double[i64](21) # 42
say double[f64](2.5) # 5
```

Explicit compile-time bounds work on generic functions, records and enums.
`Signed`, `Unsigned`, `Integer`, `Number` and `Scalar` reject incompatible
type arguments before specialization without runtime dispatch. See the
[native generics guide](docs/native-generics.md).

### Native C adapters (Alpha 30)

```rivet
extern fn add(a:i64,b:i64):i64 as rivet_ffi_checked_sum
say add(19,23)
```

Build the complete example with `rivet build examples/systems/foreign_scalar.rvt --link-c examples/systems/foreign_scalar.c -o foreign-demo`.
Foreign code must be explicitly selected and trusted. See [native C imports](docs/native-foreign.md).

## Performance and verification

Benchmarks validate matching outputs and report workload-specific time instead of asserting language-wide superiority. Run a small, comparable workload with the same installed C and Rust toolchains and machine:

```sh
python -m benchmarks.compare --size 1048576 --runs 3
python -m benchmarks.math_recurrence --iterations 1000000 --runs 3 --require-rust
```

[Native benchmark methodology](docs/native-runtime.md#benchmark) · [CI workflow](.github/workflows/ci.yml)

Run the full compiler test suite from the repository root:

```sh
python -m unittest discover -s tests -v
```

Linux native sanitizer checks (GCC/Clang with sanitizer support):

```sh
PYTHONPATH=. python tests/native_sanitizers.py
```

CI tests Windows, Linux and macOS; it produces unsigned, checksummed previews. These are **not stable installers**. Signed releases, clean-machine installation and broader native/verification gates remain open. Review [release-readiness](docs/release-readiness.md) before distributing.

## Project and community

- [Contributing](CONTRIBUTING.md)
- [Code of Conduct](CODE_OF_CONDUCT.md)
- [Security policy](SECURITY.md)
- [Governance](GOVERNANCE.md)
- [Support](SUPPORT.md)
- [Changelog](CHANGELOG.md)

Rivet's original software and documentation are licensed under [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for attribution and branding scope. The license does not imply endorsement or trademark rights.
