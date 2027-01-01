# Security policy

Rivet is an **experimental alpha** systems language, compiler and managed runtime. It is not a secure sandbox, formally verified compiler, or production-security guarantee.

## Reporting a vulnerability

Use [Report a vulnerability](https://github.com/Vidzzzzz17/rivet/security/advisories/new) on GitHub if available to you. If private reporting is unavailable, open a general request for a private reporting channel **without exploit details, credentials, private source or affected user data**. Do not post sensitive findings to a public issue or PR.

A useful private report includes the affected commit/version and component, platform and compiler versions, minimized reproduction, expected and actual behavior, impact, and any relevant logs with secrets removed. Test only systems and code you are authorized to test. The maintainer assesses reports on a best-effort basis; no fixed response SLA is promised. Allow reasonable time for review and remediation before public disclosure.

## Supported versions

| Version | Security maintenance |
| --- | --- |
| Current development branch and latest verified alpha | Best effort, subject to review and available fixes |
| Older alphas and bytecode artifacts | No security-backport commitment |
| Stable production versions | None yet |

See [version metadata](pyproject.toml), [CI](https://github.com/Vidzzzzz17/rivet/actions/workflows/ci.yml), and [release readiness](docs/release-readiness.md).

## System and scope

The repository contains the Rivet lexer/parser, managed checker and bytecode VM, C11-emitting native compiler, project locking/build tools, proof checker, language server, packaging scripts, website generator and CI. Report meaningful boundary violations in any of these components.

## Threat model and trust boundaries

- Source text, project manifests, imports, serialized bytecode and proof certificates can be malformed. Parsing, validation and diagnostics should reject invalid or unsupported inputs safely. Editor analysis must not execute an untrusted document.
- The managed runtime exposes filesystem, system and networking functions; native programs inherit the process's OS permissions. Treat source, bytecode, native binaries and external modules as executable code. The compiler and trusted host GCC/Clang toolchain are **not sandbox isolation mechanisms**.
- Local project locks bind exact source bytes and reject unlisted or escaping imports; a lock is not a signature or permission boundary for arbitrary execution.
- The native backend checks bounds, conversions, ownership, borrow origins, typed operations, and contract conditions. Its generated C and platform toolchain remain part of the trusted computing base.
- Explicitly linked foreign C adapters and object files are trusted executable code. Rivet checks declared scalar argument/result types and specific boundary values, not the foreign implementation’s ABI correctness, memory safety or effects. Never link untrusted inputs; no implicit foreign-code download or loading.
- Scoped native IPv4 clients/listeners have checked limits and I/O deadlines. A trusted handler is not preempted by its I/O deadline. The network protocol has no implicit TLS or authentication.

## Security invariants

Report reproducible failures such as:

- path traversal, symlink escapes or unreviewed source changes defeating the locked project snapshot;
- memory corruption, invalid native bounds or lifetime checks, use-after-move/free, integer or floating-point guard bypass, or unexpected resource leaks;
- invalid bytecode or proof certificates accepted as valid, incorrect proof classification, or loss of required runtime checks;
- untrusted LSP documents unexpectedly executing code or unsafe resource use through malformed input;
- unsafe C ABI boundary behavior, unexpected socket/resource handling, artifact integrity failures, or credential/supply-chain exposure.

Severity depends on realistic reachability, violated trust boundary and impact; a mere crash of intentionally untrusted executed code is not automatically a sandbox escape. Still report compiler crashes, malformed-input handling and denial-of-service issues with reproducers; the maintainer will evaluate them rather than automatically excluding them.

## Known limitations

Native compiler/ABI coverage and verification are incomplete. Proof certificates cover a narrow explicit affine IR, not all Rivet source or generated code. Generalized lifetimes, comprehensive C FFI, async networking, signed releases, reproducible native binaries, and clean-machine release validation remain open. Preview SHA-256 checksums detect corruption but do not establish signer identity. Passing tests and scanner results are evidence, not a guarantee.
