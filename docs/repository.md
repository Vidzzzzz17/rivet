# Repository structure

Rivet retains stable source and entry-point paths to avoid breaking builds or examples.

| Path | Responsibility |
| --- | --- |
| `rivet/lexer.py`, `parser.py`, `ast_nodes.py`, `tokens.py` | Source language front end and AST. |
| `rivet/compiler.py`, `optimizer.py`, `bytecode.py`, `bytecode_io.py`, `vm.py` | Managed bytecode path. |
| `rivet/interpreter.py`, `runtime.py`, `stdlib.py`, `builtins.py`, `methods.py` | Managed interpreter and runtime behavior. |
| `rivet/native.py`, `native_generics.py`, `native_modules.py`, `native_type_syntax.py` | Typed native checking, specialization, lowering and C11 emission. |
| `rivet/checker.py`, `proof_certificate.py` | Advisory managed checking and independent affine-certificate tooling. |
| `rivet/cli.py`, `project.py`, `lsp.py`, `formatter.py` | CLI, locked project tooling, basic LSP and source formatting. |
| `tests/` | Positive, negative and regression tests; native execution and sanitizer fixtures. |
| `examples/` | Managed examples and native systems fixtures; use the directories as documented. |
| `benchmarks/` | Reproducible output-verified benchmarks. |
| `scripts/package_preview.py` | Unsigned preview package and checksum manifests. |
| `editors/` | Editor grammar. |
| `website/` | Static generator, pinned references, generated pages and assets. |
| `.github/` | CI, security analysis, dependency configuration and contribution templates. |

## Maintenance rules

- Keep behavior and tests close to the responsible module. Add regression cases for defects, including compile-fail tests for invalid native programs.
- Avoid moving files merely for aesthetics; public paths and CLI commands are compatibility surfaces.
- Keep current documentation in `docs/`; website snapshots are intentionally pinned and must not be silently presented as current.
- Modify website generator inputs and rebuild; keep generated output committed when it is part of the website.
- Commit source, not transient build products or credentials.
- Use [CONTRIBUTING.md](../CONTRIBUTING.md) for validation commands and [release-readiness](release-readiness.md) for release gates.
