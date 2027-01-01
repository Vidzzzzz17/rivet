# Seeded native property and differential corpus

The compiler's example-based regression tests are complemented by a bounded,
repeatable generated corpus. This is not open-ended coverage-guided fuzzing
or whole-compiler verification. All source programs are generated locally
from four fixed seeds, and no network, downloaded models, or third-party
test dependency is required. An independent reference generator uses Python
arbitrary-precision integers, ordinary lists, and explicit control-flow
simulation; it imports neither Rivet's interpreter nor its compiler.

## Coverage

The corpus currently has 424 independently identified source cases:

- 248 successful cases: checked two-operation arithmetic across all six
  native integer widths with signed and unsigned boundaries, floor
  remainder and truncated division; bounded loops including endpoint
  capture, break/continue and iteration-variable changes; exact
  push/pop/clear/fill/copy-with-overlap/reserve, lexical view writes,
  vector moves and state observations; copyable array independence and
  disjoint-reference writes; argument/index evaluation order, short-circuit
  side effects and owned values returned to and consumed by functions.
- 68 expected runtime traps: checked arithmetic overflow, zero divisors,
  buffer index and slice bounds, empty vector pop, and an intermediate
  signed sum overflow despite an in-range final mathematical sum.
- 108 expected static rejections: overlapping exclusive arguments,
  conservatively unknown dynamic indices, moved-from owners, and writes,
  moves or resize while a live loan exists.

Every successful case compares exact output to the independent oracle,
including vector length and every element after each modeled mutation.
No hash collision can conceal a difference in those observations. The
trap tests check a native failure exit code, empty stdout, and a relevant
Rivet diagnostic; they also reject sanitizer-only runtime errors. Static
rejection tests require the matching diagnostic family. Each successful
and runtime-trap case is executed in two configurations:

1. Generated C with O0, tracked heap allocation/drop balance, and, on
   Linux, undefined-behavior plus floating-cast sanitizers.
2. The normal native build API with O3 and ordinary checked runtime
   semantics.

The corpus size, vector length, loop limits, per-build source batch and
process timeouts are bounded. Each successful batch contains at most
16 independent lexical programs and prints the case ID before its output.
The trap program dispatches one generated case per child process. There
is no growing unbounded seed loop in regular CI. If a supported native C
toolchain is absent, executable tests are explicitly skipped rather than
reported as successful; static tests still run.

## Running and replaying

Run the focused test module from the repository root:

```sh
python -m unittest discover -s tests -p test_native_property_corpus.py -v
```

List the exact IDs, reference outcomes, and source for a failing case:

```sh
python tests/native_property_corpus.py --list
python tests/native_property_corpus.py --expected 17-arith-00
python tests/native_property_corpus.py --case 17-arith-00 > repro.rvt
python -m rivet build repro.rvt -o repro
./repro
```

On Windows use an EXE output name and run it through the normal shell.
A batch checker failure reports a separately replayable source case when
the checker can isolate it; behavioral mismatches identify the exact
case, configuration, observed and expected output. The standalone
source is intentionally small enough to inspect and reduce. A trap or
static rejection case is supposed to fail; do not remove safety checks
to make it run. The corpus generator uses a simple explicit 64-bit
pseudo-random state update rather than depending on a changing external
random implementation. A checked SHA-256 fingerprint identifies the
corpus; if adding cases or changing reference semantics deliberately,
review the expected outcomes and update the fingerprint and counts.

## Limits

The corpus exercises implemented native syntax and bounded workloads.
It does not establish formal language soundness, memory safety for all
possible programs, semantic equivalence for unsupported language
features, or performance superiority over other languages. It does not
replace native sanitizer checks, targeted regression tests, broader
fuzzing or cross-platform release verification. A future coverage-guided
fuzzer can grow from these deterministic source cases.
