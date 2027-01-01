<div align="center">
  <img src="website/assets/rivet-logo.png" alt="Rivet" width="220" />

  <h1>Rivet</h1>
  <p>Readable by design. Fastened by proof.</p>

  [Learn](docs/README.md) · [Install](#start-here) · [Releases](https://github.com/Vidzzzzz17/rivet/releases) · [Contribute](CONTRIBUTING.md)

  [![CI](https://github.com/Vidzzzzz17/rivet/actions/workflows/ci.yml/badge.svg)](https://github.com/Vidzzzzz17/rivet/actions/workflows/ci.yml)
  [![Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-30363d?style=flat)](LICENSE)
</div>

Rivet is a contract-oriented systems programming language by Vidit Sharma. It puts readable syntax, checked native execution and explicit ownership in one toolchain.

```rivet
fn square[T: Number](x: T): T = x * x

say square[i64](12) # 144
say square[f64](2.5) # 6.25
```

Rivet compiles its native subset to portable C11 and machine code. Native binaries run without Python. The managed language also has an interpreter and bytecode VM.

> [!NOTE]
> Rivet is an experimental alpha. The [published Alpha 30 preview](https://github.com/Vidzzzzz17/rivet/releases/tag/v1.2.0a30) is unsigned. This development source adds generic type bounds and module-linked static traits; those require a newer checkout. See [current version](pyproject.toml), [changelog](CHANGELOG.md) and [release gates](docs/release-readiness.md). Rivet is not yet a production-ready replacement for mature systems languages.

## Start here

Use Python 3.9 or newer. Native compilation additionally needs GCC or Clang and your platform SDK.

```sh
git clone https://github.com/Vidzzzzz17/rivet.git
cd rivet
python -m rivet --version
python -m rivet build examples/systems/static_traits.rvt -o traits
./traits
```

Expected output: `42` and `18`. This example uses the newer development source. On Windows use `-o traits.exe` and `.\traits.exe`. Always use a fresh output name. [Full setup and commands →](docs/toolchain.md)

For prebuilt packages, follow the [release guide](docs/RELEASE-ALPHA30.md) and verify SHA-256 checksums. The current public packages are previews, not signed installers.

## The language

| Design | Explore |
| :--- | :--- |
| **Types** — checked numerics, records, enums, generics and module-linked static traits | [Types](docs/native-types.md) · [Traits](docs/native-traits.md) |
| **Ownership** — moves, zero-copy slices, checked nested partial record moves, balanced loop extraction, indexed vector removal and explicit borrowed return origins | [Borrows](docs/native-borrows.md) · [Views](docs/native-views.md) · [Range borrows](docs/native-range-borrows.md) · [Partial members](docs/native-partial-members.md) · [Nested paths](docs/native-nested-partial.md) |
| **Contracts** — runtime pre/postconditions and scoped proof checking | [Proof certificates](docs/proof-certificates.md) |
| **Systems** — native files, scoped TCP, UDP datagrams, checked math, bounded parallel mapping, explicit host resolution and trusted C adapters | [I/O](docs/native-io.md) · [C ABI](docs/native-abi.md) · [Slice exports](docs/native-abi-spans.md) · [C imports](docs/native-foreign.md) · [Numeric spans](docs/native-foreign-spans.md) · [Parallel map](docs/native-parallel-map.md) · [DNS](docs/native-resolver.md) · [UDP](docs/native-udp.md) |
| **Toolchain** — interpreter, VM, native compiler, formatter and locked projects | [Native compiler](docs/native.md) · [Projects](docs/native-projects.md) |

The managed and native subsets are distinct. Proof certificates cover a narrow explicit-IR model, not the entire compiler or binary. Rivet is not a sandbox.

## Explore the repository

```text
rivet/       compiler and runtime
examples/    programs and project templates
docs/        language reference and technical guides
tests/       correctness and regression tests
benchmarks/  measured comparisons
editors/     editor grammar
scripts/     packaging and release tooling
website/     project site
.github/     repository automation
```

[Documentation index](docs/README.md) · [Architecture and repository guide](docs/repository.md) · [Examples](examples/) · [Website source](website/README.md)

## Verify it

```sh
python -m unittest discover -s tests -v
python -m benchmarks.compare --size 1048576 --runs 3
```

The [CI matrix](https://github.com/Vidzzzzz17/rivet/actions/workflows/ci.yml) tests Windows, Linux and macOS; the [CodeQL workflow](.github/workflows/codeql.yml) analyses the Python implementation. Benchmarks report equivalent, output-checked workloads instead of a language-wide speed ranking. [Performance methodology](docs/native-runtime.md#benchmark) · [Readiness](docs/release-readiness.md)

---

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Support](SUPPORT.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Governance](GOVERNANCE.md) · [Change log](CHANGELOG.md)

Licensed under [Apache 2.0](LICENSE). See [NOTICE](NOTICE) for attribution and branding rights.
