# Project governance

Rivet is maintained by Vidit Sharma, with contributions reviewed through GitHub. The goal is an independently useful systems language with readable syntax, predictable checked behavior, and honest evidence.

## Decisions and changes

- Keep the maintained language, documentation, examples, tests and packaging workflow in this canonical repository.
- Changes should be scoped, reviewed and verified on a branch; preserve compatibility and regression tests. Significant language or ABI changes should record rationale, migration implications and acceptance criteria.
- Maintainer decisions prioritize correctness, safety, reproducibility and the documented release gates.
- Stable-release declarations require evidence for those gates. A CI-green alpha, unsigned artifact, or individual benchmark is not a stable release or competitive-parity claim.
- No forced history rewrite, removal of attribution or contributor identity changes are part of routine maintenance.

## Responsibilities

The maintainer coordinates review, merge decisions, security reports, contributor conduct and releases. Contributors are expected to follow [CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), and [SECURITY.md](SECURITY.md).

The repository documents what has been independently tested; claims about future work remain plans until verified.
