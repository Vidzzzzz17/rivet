# VM control-flow unwinding (alpha 17)

The prior bytecode compiler incorrectly bypassed `finally` on some loop
exits, and the VM's single pending return could skip an outer finalizer.
The AST interpreter's correct results provided an independent oracle.

```rivet
let cleaned=0
for i in 0..3
    try
        continue
    finally
        cleaned+=1
    end
end
say cleaned
```

Both engines now print 3 (the previous VM printed 0). Nested finalizers run
from inner to outer before a return or an unwinding loop jump. A `finally`
can itself return, break, continue or throw, replacing a pending completion
when the new control flow exits that finalizer. A nested catch **inside** a
finalizer does not discard its pending completion. Loops inside a finalizer
can finish normally without consuming the outer pending return or exception.

The compiler emits a structured `UNWIND_JUMP` instruction only when a loop
exit crosses a lexical try/finally boundary. The instruction carries its
target and target scope, handler and finalizer depths. Ordinary hot loops
retain direct jumps, not a per-iteration unwinder.

The VM stores one suspended completion per active finalizer, restores stack
and lexical scope at a handler boundary, and resumes completion at the end
of the finalizer. Break targets preserve the enclosing for-loop iterators
and remove only the breaking loop's iterator. Nested handlers retain their
own entry stack/scope and finalizer depth. The bytecode optimizer recognizes
the new structured jump target and remaps it when folding instructions.

Invalid break or continue outside a loop is now rejected by the compiler with
a Rivet diagnostic (previously break could raise a host IndexError while
continue was silently ignored). A nested function cannot break its caller's
loop.

## Compiled format

JSON `.rvtc` format version 2 records the new structured jumps. Version 1
files cannot recover missing finalizer exits from their already-compiled
instructions, so loading them fails with an explicit recompile diagnostic.
Recompile the original `.rvt` file:

```sh
python -m rivet compile program.rvt -o program.rvtc
python -m rivet program.rvtc
```

Existing source syntax is unchanged. No old files are automatically deleted
or rewritten. As before, run only trusted source and bytecode: the VM is
not a sandbox, has no optional instruction-fuel limit yet, and the full
compiler and runtime are not formally verified.

## Tests

```sh
python -m unittest discover -s tests -p test_vm_unwind.py -v
```

The tests compare the AST interpreter, optimized and unoptimized VM, and
serialized bytecode against exact expected output. They cover nested returns,
loop breaks/continues, caught and uncaught exceptions, replacement of pending
actions, nested normal finalizers, iterator preservation, illegal loop
control, old bytecode rejection, malformed structured jumps, and 150 seeded nested control-flow programs.
