# Rivet v1.0

> *"Easier than Python, fastened by proof."*

Rivet (`.rvt`) is a complete, zero-dependency programming language written in Python 3.9+ with a **bytecode compiler, stack-based virtual machine, disassembler, static contract checker, structs with invariants, module/import system, error handling, formatter, test runner, and built-in standard library**.

## Highlights

- **Bytecode VM + Reference Interpreter** — compiles `.rvt` to bytecode and executes on a stack VM by default (`--engine vm` or `--engine interp`), with `rivet dis` to inspect instructions
- **Built-in Formal Contracts** — `requires` preconditions, `ensures` postconditions (with `result` and `old(...)` entry snapshots), and `struct` `invariant`s enforced at runtime with concrete witness diagnostics
- **Dataflow Static Checker (`rivet check`)** — catches undefined variables, misplaced `break`/`continue`/`return`, arity mismatches, constant-unsatisfiable contracts, and constant-propagated precondition violations (`let z = 0; divide(5, z)`)
- **Structs, Methods & Dot Access** — `struct Name ... invariant ... fn init(...) ... end`, `self`, bound methods, and method chaining on strings, lists, and maps (`" hi ".trim().upper()`, `nums.filter(...).map(...)`)
- **Error Handling** — `try ... catch err ... finally ... end` and `throw`, including catching `ContractError` as structured error maps (`err.kind`, `err.message`, `err.line`)
- **Modules & Standard Library** — `import "math"`, `import "helpers.rvt" as h`, `from "json" import parse, stringify`, with built-in zero-dep modules: `math`, `fs`, `json`, `time`, `random`, `sys`, `re`, `http`
- **Modern Ergonomics** — default parameter values, variadic `*rest` parameters, compound assignments (`+=`, `-=`, `*=`, `/=`, `%=`), full `{expr}` string interpolation, lexical closures, explicit `end` blocks
- **Complete Tooling** — `rivet run`, `check`, `dis`, `fmt`, `test`, `ast`, `tokens`, multi-line interactive `repl`, `pyproject.toml`, and VS Code syntax grammar (`editors/rivet.tmLanguage.json`)

## Quick Start

```bash
# Optional: install the `rivet` command globally
pip install -e .

# Run scripts on the bytecode VM (default) or AST interpreter
python -m rivet examples/structs.rvt
python -m rivet run --engine interp examples/stdlib_and_errors.rvt

# Static & dataflow contract verification
python -m rivet check examples/contracts.rvt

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
