# Security

Rivet is an experimental alpha, not a sandbox or a formally verified compiler. Do not run untrusted Rivet source, bytecode, native programs or foreign C adapters with sensitive privileges.

## Report privately

Use [GitHub private vulnerability reporting](https://github.com/Vidzzzzz17/rivet/security/advisories/new) when available. If it is unavailable, ask for a private reporting channel without disclosing the vulnerability publicly.

Include the affected version or commit, platform and compiler, a minimal synthetic reproduction, impact, expected behavior and actual behavior. Remove secrets, private source and user data. Test only systems you are authorized to test.

The maintainer reviews reports on a best-effort basis, without a guaranteed response time. Allow reasonable time for review and remediation before public disclosure.

## Supported versions

| Version | Maintenance |
| :--- | :--- |
| Current source and latest verified alpha | Best effort |
| Older alphas and bytecode | No committed backports |
| Stable releases | None yet |

## Security boundaries

Compiler validation, checked ownership and arithmetic, project path restrictions and bytecode/certificate validation are intended to reject unsafe or malformed inputs. The host C toolchain and explicitly linked C adapters are trusted. Native networking is not automatically encrypted or authenticated.

Report memory corruption, checker bypasses, proof errors, loss of runtime checks, path traversal, invalid artifact acceptance, unexpected code execution in editor analysis and supply-chain exposure. Compiler crashes and resource-exhaustion defects with a reproducible impact are also welcome.

[Security model and limitations](docs/security-model.md) · [Release readiness](docs/release-readiness.md) · [CodeQL](.github/workflows/codeql.yml)
