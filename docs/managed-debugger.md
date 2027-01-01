# Local managed bytecode debugger

Rivet's managed VM has an experimental, terminal-based local debugger. It runs
actual Rivet bytecode through the existing virtual machine and observes the
instruction about to execute. This is not a native debugger: C11-generated
executables, native stack unwinding, machine instruction debugging and VS Code
debug-adapter integration are not included.

## Try it

Save this as example.rvt:

~~~rivet
fn double(x)
    let local = x + 1
    return local * 2
end

let count = 20
let result = double(count)
say result
~~~

Run the debugger and stop before the first executable source instruction:

~~~sh
python -m rivet debug example.rvt
~~~

At the (rivet-debug) prompt, enter these commands one at a time:

~~~text
break 2
continue
locals
step
print local
continue
~~~

The paused function shows x = 20. On the next source line, local = 21. The
program subsequently prints 42 on stdout. This is the actual managed VM
execution, rather than replayed or precomputed output.

Start running until a preconfigured breakpoint:

~~~sh
python -m rivet debug example.rvt --break 2 --continue
~~~

The option --break / -b can be repeated. The breakpoint refers to the
entry source. For serialized managed bytecode:

~~~sh
python -m rivet compile example.rvt -o example.rvtc
python -m rivet debug example.rvtc -b 2 --continue
~~~

Serialized input uses the existing bounded RVTC loader and embedded source
spans. It does not open the original source file to display a line. Source
debugging compiles without the peephole optimizer to preserve instruction
locations; precompiled bytecode uses whatever spans the serializer retained.

## Commands

| Command | What it does |
| --- | --- |
| step / s | Pause at the next distinct source-line visit, including a call into another function |
| stepi / si | Pause at the very next VM opcode, including bookkeeping |
| continue / c | Execute until an enabled breakpoint or program termination |
| break LINE / b LINE | Set a breakpoint on an executable source instruction in the paused file |
| clear LINE | Remove that file's breakpoint |
| breakpoints | List enabled file/line breakpoints |
| locals | Read visible lexical bindings; nearest scope wins |
| print NAME / p NAME | Inspect one binding, without evaluating expressions |
| where | Show current filename, line, function, opcode and instruction pointer |
| quit / q | Stop the run before executing the pending instruction |
| help / h | List commands |

A line breakpoint is checked before the first executable instruction on each
visit to its source line. Loops can revisit a line; the debugger does not stop
on each opcode of one visit. Blank/comment-only lines, implicit epilogues,
and compiler-only bookkeeping are not breakpoint targets. Multiple expressions
on one line can share a location; source stepping is approximate to the retained
spans. Opcode stepping remains available if exact instruction order matters.
The debugger also traces managed imports, function bodies, contracts and default
expressions in the same execution, but not the internals of Python/stdlib
builtins. Set a breakpoint in a paused imported file using its line number.

## Limits and execution boundary

- The default budget is 1,000,000 VM instructions; override it using
  --max-instructions (1 through 10,000,000). It counts each observed dispatch,
  including bytecode in managed imports and contracts. Budget exhaustion exits
  with status 2; a Rivet exception handler cannot catch debugger cancellation
  or a debugger budget limit.
- Source entry files are bounded to 2 MiB; serialized entry files retain the
  loader's 16 MiB limit. A debugger command is bounded to 4,096 characters,
  breakpoints to 256, and visible-value display to 64 bindings. Inspection
  previews depth, item count, node count and output size and recognizes cycles.
- Inspection is read-only and deliberately does not evaluate Rivet expressions,
  run instance invariants, call methods/getters, or invoke arbitrary host-object
  representations. Very large integers and unknown host objects display as
  summaries. It never exposes an arbitrary memory address.
- A normal completion or intentional quit/EOF returns status 0. Program errors
  return 1 with bounded diagnostics, configuration/debug-limit errors return 2,
  and Ctrl+C returns 130.
- The actual program runs with the normal managed VM's privileges and can use
  its ordinary I/O. This is not a security sandbox. The opcode budget cannot
  interrupt time spent inside a blocking Python/stdlib call or bound the
  program's allocation or output. A program using standard input shares it
  with the interactive debugger. Quitting does not undo completed effects or
  promise to execute remaining Rivet finally blocks.
- Debugger prompts, locations, values and status go to stderr; program output
  stays on stdout. Pipe scripted commands to stdin for repeatable testing.
- Normal VM execution uses its original instruction-list dispatch. The
  instruction proxy is constructed only when a caller explicitly supplies a
  trace hook; there is no conditional trace branch inside the normal VM's
  per-instruction execution loop.

## Verification

~~~sh
python -m unittest discover -s tests -p test_debugger.py -v
~~~

The tests cover source and serialized execution, function arguments and locals,
instruction stepping, repeated loop breakpoints, import tracing, clear/list,
EOF and quit before effects, bounded displays including cycles and instance
inspection without invariants, budget abort, and normal VM output/cleanup parity.
