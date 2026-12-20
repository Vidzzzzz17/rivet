# Rivet

> *"Easier than Python, fastened by proof."*

Rivet (`.rvt`) is a clean, beginner- and AI-friendly programming language implemented completely from scratch in Python 3.9+ with **zero third-party dependencies**.

## Features

- **Clean explicit blocks** — `if` / `elif` / `else` / `end`, `while` / `end`, `for` / `end`, `fn` / `end` (no indentation bugs)
- **Full string interpolation** — `"Hello, {name}!"`, arbitrary expressions inside `{...}`, nested strings/braces, and escaped `\{` / `\}`
- **Built-in function contracts** — `requires` preconditions and `ensures` postconditions (with `result`, `old(...)` entry snapshots, optional messages, and witness diagnostics on failure)
- **Static contract & scope checker** — `rivet check` catches undefined variables, misplaced `break`/`continue`/`return`, arity mismatches, and constant-argument precondition violations before running
- **First-class functions & lexical closures** — named `fn name(...) ... end` and anonymous `fn(...) ... end`
- **Core data types** — `int`, `float`, `string`, `bool` (`true`/`false`), `none`, lists `[1, 2, 3]`, maps `{"key": value}`, with `bool`/`int` kept strictly distinct in equality and map keys

## Quick Start

From the `rivet/` directory:

```bash
# Run a Rivet script
python -m rivet examples/hello.rvt
python -m rivet run examples/contracts.rvt

# Run static analysis & constant-contract verification
python -m rivet check examples/contracts.rvt

# Inspect tokens or AST
python -m rivet tokens examples/hello.rvt
python -m rivet ast examples/hello.rvt

# Start the interactive REPL
python -m rivet
```

## Example

```rivet
fn divide(a, b)
    requires b != 0 "cannot divide by zero"
    ensures result * b == a
    return a / b
end

say "10 / 2 = {divide(10, 2)}"
```

If a contract fails at runtime, Rivet reports the exact condition, source line, caret, call stack, and concrete variable values (witness):

```text
ContractError: `requires` contract failed in `divide`: cannot divide by zero
  --> demo.rvt:2:5
     |
   2 |     requires b != 0 "cannot divide by zero"
     |     ^^^^^^^^
   = condition: requires b != 0
   = values:    b = 0
```

## Language Reference

| Feature | Syntax |
| --- | --- |
| Variables | `let x = 10` (declare), `x = 20` (reassign) |
| Output | `say "Value is {x}"` |
| Comments | `# single-line comment` |
| Conditionals | `if cond ... elif cond ... else ... end` |
| Loops | `while cond ... end`, `for x in 0..10 ... end`, `for x in items ... end` |
| Loop control | `break`, `continue` |
| Functions | `fn name(a, b) ... return ... end`, anonymous `fn(a, b) ... end` |
| Contracts | `requires expr "msg"`, `ensures expr "msg"` (`result`, `old(expr)`) |
| Collections | `[1, 2, 3]`, `{"k": v}`, `a[0] = 5`, `m["k"] = 99` |
| Operators | `+`, `-`, `*`, `/`, `%`, `==`, `!=`, `<`, `<=`, `>`, `>=`, `and`, `or`, `not`, `..` |

### Built-in Functions

- **Core / types:** `len(x)`, `type(x)`, `str(x)`, `int(x)`, `float(x)`, `bool(x)`, `assert(cond, msg?)`, `input(prompt?)`
- **Math:** `abs(x)`, `min(...)`, `max(...)`, `floor(x)`, `ceil(x)`, `round(x, n?)`, `sqrt(x)`
- **Collections:** `range(start, stop?, step?)`, `push(list, val)`, `pop(list, idx?)`, `contains(col, item)`, `keys(map)`, `values(map)`, `slice(seq, start, end?)`
- **Strings:** `upper(s)`, `lower(s)`, `trim(s)`, `split(s, sep?)`, `join(list, sep?)`, `replace(s, old, new)`, `starts_with(s, prefix)`, `ends_with(s, suffix)`

## Running Tests

```bash
python -m unittest discover -s tests -v
```
