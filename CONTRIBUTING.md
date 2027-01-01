# Contributing to Rivet

Rivet welcomes targeted, reproducible improvements. This is an alpha compiler; correctness, safety and useful documentation take priority over broad feature claims. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Before changing source

- Check the [readiness audit](docs/release-readiness.md), [completion plan](docs/completion-plan.md), and existing issues/PRs.
- Open an issue first for a new syntax rule, type-system or ABI change, security boundary, breaking change, or release-process proposal.
- Report suspected vulnerabilities privately, as described in [SECURITY.md](SECURITY.md).
- Use a focused branch and keep existing entry points and compile/check flags stable unless an intentional compatibility change is documented.

## Setup and test

Use Python 3.9+ and GCC or Clang for native work. The package has no third-party runtime dependencies.

```sh
python -m pip install -e .
python -m rivet --version
python -m unittest discover -s tests -v
python -m rivet native-check examples/native.rvt
python -m rivet build examples/native.rvt -o native-example
```

Use a fresh output name, and add `.exe` for Windows. Run Linux sanitizer checks when changing native lowering, memory, arithmetic, ownership, file or network code:

```sh
PYTHONPATH=. python tests/native_sanitizers.py
```

For website changes, rebuild generated HTML from the source generator:

```sh
python website/build.py
git diff -- website/
```

Tests that use TCP must bind to loopback; do not target public services. Benchmarks must compare equivalent semantics and validate outputs, recording compiler, optimization level, OS, and sample counts.

## Pull requests

Include a problem statement, the intended behavior, tests (positive and negative when relevant), compatibility or migration notes, and changed documentation. Do not put secrets, private user data, generated executables, cache files or temporary archives in commits. Do not weaken a guard or remove a regression test just to make CI pass. Keep managed and native capabilities clearly distinguished. A passing test is not proof of absence of vulnerabilities or stable-language parity.

All contributions intended for inclusion in Rivet's original software and documentation are submitted under the project's [Apache-2.0 license](LICENSE), subject to that license's terms. Only contribute material you are authorized to share; identify third-party code, assets and their terms. Branding usage is separate. See [NOTICE](NOTICE).
