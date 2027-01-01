# Rivet v1.2 (development preview)

> *"Easier than Python, fastened by proof."*

Rivet by Vidit Sharma · [Canonical repository](https://github.com/Vidzzzzz17/rivet)

Rivet (`.rvt`) is an experimental systems programming language with its own syntax, checked native C11-to-machine-code compiler, and a Python 3.9+ compiler toolchain. It also includes an **optimizing bytecode compiler, JSON `.rvtc` bytecode serializer, stack-based VM, disassembler, branch-sensitive contract prover, structs with invariants, module/import system, error handling, formatter, test runner, and built-in standard library**.

Latest compiler version: [package metadata](pyproject.toml). The [cross-platform CI runs](https://github.com/Vidzzzzz17/rivet/actions/workflows/ci.yml) show the verified commit, tests and available unsigned preview artifacts (temporary, not stable installers). [Alpha 27 main verification](https://github.com/Vidzzzzz17/rivet/actions/runs/53121546941) passed 314 tests per platform; earlier results are historical, not a speed guarantee.

## Highlights

- **Optimizing Bytecode VM + `.rvtc` Compilation** — peephole optimizer (constant folding, dead literal removal, redundant jump elimination), JSON `.rvtc` bytecode cache (`rivet compile`), `--time` profiling, and `rivet dis` disassembly (`--engine vm` or `--engine interp`)
- **Branch-Sensitive Contract Prover (`rivet check --proofs`)** — reports every call-site precondition as `PROVEN`, `RUNTIME`, or `VIOLATED` using constant propagation, interval/non-zero facts across `if`/`elif`/`else`/`while` branches, and catches stdlib export typos with fuzzy suggestions
- **Built-in Formal Contracts** — `requires`, `ensures` (with `result` and `old(...)` entry snapshots), and `struct` `invariant`s with concrete witness values on failure
- **Fuzzy "Did you mean...?" Diagnostics** — helpful suggestions on typos in variables, struct fields/methods, map keys, stdlib imports, and built-in methods
- **Structs, Methods, Range Slicing & Dot Access** — `struct Name ... invariant ... fn init(...) ... end`, `self`, bound methods, method chaining (`" hi ".trim().upper()`, `nums.filter(...).map(...)`), and range slicing (`nums[1..4]`, `text[0..5]`)
- **Error Handling** — `try ... catch err ... finally ... end` and `throw` (with full `finally` unwinding on `return` and `ContractError` catching)
- **Modules & Standard Library** — `import "math"`, `import "helpers.rvt" as h`, `from "json" import parse, stringify`, with zero-dep stdlib: `math`, `fs`, `json`, `time`, `random`, `sys`, `re`, `http`
- **Modern Ergonomics** — default params, variadic `*rest`, compound assignment (`+=`, `-=`, `*=`, `/=`, `%=`), `{expr}` interpolation, lexical closures, explicit `end` blocks
- **Tooling** — `run`, `compile`, `check --proofs`, `dis`, `fmt`, `test` (both `vm` and `interp`), `ast`, `tokens`, REPL (`:help`, `:vars`, `:dis`, `:check`, `:engine`), `pyproject.toml`, and VS Code grammar (`editors/rivet.tmLanguage.json`)

## Experimental native compiler

Rivet’s native compiler emits checked C11 with explicit scalar types, value records, fixed arrays,
checked indexing, call-scoped borrowing, owned heap buffers with explicit transfers, native modules, command-line arguments, binary file I/O, typed enums with value payloads, exhaustive pattern binding, recoverable file-copy status, statically specialized generic functions and value data types, immutable UTF-8 strings, checked binary slicing, bounded recursion, additional integer widths, resizable owned memory, structured native thread pairs, recoverable file reads/writes and bounded IPv4 TCP clients and callback-based scoped listeners, and uses an installed GCC or Clang toolchain to
build a real platform executable. The resulting program does not need Python
or Rivet installed.

```sh
python -m rivet build examples/native.rvt
python -m rivet emit-c examples/native.rvt
python -m rivet native-check examples/systems/record.rvt
python -m rivet build examples/systems/record.rvt
python -m rivet build examples/systems/borrows.rvt
python -m rivet build examples/systems/heap.rvt
python -m rivet build examples/systems/moves.rvt
python -m rivet build examples/systems/project/main.rvt
python -m rivet build examples/systems/file_copy.rvt
python -m rivet build examples/systems/copy_cli.rvt
python -m rivet build examples/systems/generics.rvt
python -m rivet build examples/systems/strings.rvt
python -m rivet build examples/systems/parallel.rvt
python -m rivet build examples/systems/dynamic_text.rvt
python -m rivet build examples/systems/payloads.rvt
python -m rivet build examples/systems/recoverable_file.rvt
python -m rivet build examples/systems/tcp_client.rvt
```

Run `examples/native.native` on Linux or macOS, or `examples/native.exe` on
Windows. Specify a new output path with `-o`. See [the native compiler guide](docs/native.md)
[native enum and Windows CLI guide](docs/native-enums.md),
[native generics](docs/native-generics.md),
[generic records and enums](docs/native-data-generics.md),
[native strings and slices](docs/native-strings.md),
[native systems runtime](docs/native-runtime.md),
[recoverable native I/O and TCP](docs/native-io.md),
and [systems-language roadmap](docs/roadmap.md). Native compilation is an
experimental systems-language subset, not Rust or Rattle parity. Static proof reports are
advisory and do not replace runtime checks. Run only trusted source and bytecode;
the VM's standard library can access the filesystem and network.

## Simple expression functions

```rivet
fn square(x) = x*x
say square(12)
```

No explicit return or end is needed for named single-expression functions. Both the interpreter/VM and native compiler understand this syntax; the native compiler still checks types. Use normal block functions for contracts and multiple statements.

## Native growable vectors

```rivet
let scores:Vec[i64]=vec()
push(&mut scores,42)
say scores[0]
```

Owned, typed collections with checked indexing, amortized growth and explicit moves. [Native vectors](docs/native-vectors.md) explains the limits and contracts.

## Fast checked bulk operations

```rivet
let samples:Vec[u32]=vec()
push(&mut samples,u32(42))
say sum_range(&samples,0,len(samples))
```

One range check, zero copying, checked numeric semantics. [Bulk native operations](docs/native-bulk.md) explains the proof and benchmarks.

## Native floating-point numerics

```rivet
let distance: f64 = 12.5
let seconds = 2.0
say distance / seconds
say f64_hypot(3.0, 4.0)
```

Finite binary64 arithmetic, explicit conversion, scientific literals and typed containers. 22 checked native mathematical operations cover geometry, rounding, powers, logarithms and explicit fused multiply-add. Invalid domains, overflow and division by zero trap; normal rounding is permitted. [Native numerics](docs/native-numerics.md) explains semantics and benchmark.

## Return borrowed views

```rivet
fn tail[T](items: &Slice[T], start: i64): &Slice[T]
    return view(&items, start, len(items))
end
let data = [10,20,30]
let part = tail[i64](view(&data,0,3),1)
say part[0]
```

Input-derived slices preserve the caller’s lexical loan and require no element copy. Local-storage escapes, root mutation while borrowed, and unsupported reference returns are rejected. See [borrowed views](docs/native-views.md#alpha-26-return-borrowed-subranges).

## Systems tooling

- [Locked local projects](docs/native-projects.md): `init/check/status/lock/verify/build` with starter templates, exact source hashes and a locked snapshot.
- [Checked native C ABI libraries and optimization modes](docs/native-abi.md): build a scalar DLL/shared library and generate the matching C header, contain checked contract failures, benchmark explicit optimizer modes.
- [Completion plan](docs/completion-plan.md): the single-project milestones and production-release gates.
- [Language server](docs/language-server.md): `python -m rivet.lsp` for stdio LSP diagnostics and declaration symbols.
- [Independent affine proof certificates](docs/proof-certificates.md): `python -m rivet.proof_certificate prove/check` over explicit bounded IR, not the compiled machine code.
- [Unsigned preview packages](docs/native-runtime.md#preview-distribution): compiler wheel, native demo executables and SHA-256 manifests.
- [Native benchmark](docs/native-runtime.md#benchmark): `python -m benchmarks.compare` compares a single checksum workload against C and Rust if installed; no broad performance claim.

## Native project quickstart

```sh
python -m rivet.project --root myapp init --template module
python -m rivet.project --root myapp check
python -m rivet.project --root myapp status --json
python -m rivet.project --root myapp build
./myapp/build/myapp
```

The two-file starter prints `42`. On Windows, run
`.\myapp\build\myapp.exe`. Create a new directory; existing projects are
never overwritten by `init`. A lock made by a previous compiler version
needs explicit review and `lock --update` before building with Alpha 17.

## Correct cleanup on control-flow exits

The VM now executes nested `finally` blocks when breaking, continuing, returning or throwing. Ordinary loops retain direct jump instructions. [Control-flow semantics](docs/vm-unwinding.md) explains the repair and bytecode format change. Recompile older `.rvtc` files from source.

## Quick Start

```bash
# Optional: install the `rivet` command globally
pip install -e .

# Run scripts on the bytecode VM (default), with timing, or compile to .rvtc
python -m rivet run --time examples/structs.rvt
python -m rivet compile examples/structs.rvt
python -m rivet examples/structs.rvtc
python -m rivet run --engine interp examples/stdlib_and_errors.rvt

# Static & branch-sensitive contract proofs
python -m rivet check --proofs examples/contracts.rvt

# Disassemble compiled bytecode
python -m rivet dis examples/structs.rvt

# Format a file
python -m rivet fmt --write examples/hello.rvt

# Run Rivet test files (test_*.rvt)
python -m rivet test examples

# Interactive REPL (:help, :vars, :dis, :check, :engine, :clear, :exit)
python -m rivet
```

## Example: Structs + Invariants + Contracts

```rivet
struct BankAccount
    invariant self.balance >= 0 "balance cannot be negative"

    fn init(owner, balance = 0)
        requires balance >= 0 "initial balance must be non-negative"
        self.owner = owner
        self.balance = balance
    end

    fn deposit(amount)
        requires amount > 0 "deposit must be positive"
        ensures self.balance == old(self.balance) + amount
        self.balance += amount
    end
end

let acc = BankAccount("Ada", 100)
acc.deposit(50)
say "{acc.owner}: ${acc.balance}"
```

## Standard Library Modules

| Module | Highlights |
| --- | --- |
| `math` | `pi`, `e`, `tau`, `sin`, `cos`, `tan`, `sqrt`, `log`, `pow`, `clamp`, `gcd`, `lcm`, `degrees`, `radians` |
| `fs` | `read`, `write`, `append`, `exists`, `is_file`, `is_dir`, `list_dir`, `mkdir`, `remove`, `join`, `dirname`, `basename`, `ext` |
| `json` | `parse`, `stringify` |
| `time` | `now`, `sleep`, `format`, `year`, `month`, `day` |
| `random` | `int`, `float`, `choice`, `shuffle`, `seed` |
| `sys` | `args`, `platform`, `version`, `env`, `exit`, `cwd` |
| `re` | `match`, `search`, `find_all`, `replace`, `split` |
| `http` | `get`, `post` (via Python `urllib.request`) |

## Running the Test Suite

```bash
python -m unittest discover -s tests -v
```
