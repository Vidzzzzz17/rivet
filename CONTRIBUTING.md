# Contribute

Small, well-tested changes are welcome. Rivet prioritizes correctness and safety over the number of features.

## Develop

Use Python 3.9+ and GCC or Clang for native changes.

```sh
python -m pip install -e .
python -m unittest discover -s tests -v
python -m rivet native-check examples/native.rvt
```

Use a new output filename when building native code. For Linux native memory/lowering changes, run `PYTHONPATH=. python tests/native_sanitizers.py`. Bind networking tests to loopback. For site changes, use `python website/build.py` and inspect generated diffs.

## Submit

1. Check [issues](https://github.com/Vidzzzzz17/rivet/issues), the [completion plan](docs/completion-plan.md) and [release gates](docs/release-readiness.md).
2. Discuss significant language, ABI, security-boundary or compatibility changes before implementing them. Report vulnerabilities [privately](SECURITY.md).
3. Open a focused pull request with expected behavior, positive and negative regression tests, compatibility notes and updated documentation.

Preserve existing paths and entry points unless a migration is intentional. Do not weaken safeguards or omit failing tests. Compare equivalent benchmark semantics and validate output; report compiler, options, platform and sample counts. Never commit secrets, private source, cache files or generated executables.

Contribute only material you are authorized to share. Original contributions are licensed under [Apache 2.0](LICENSE), subject to its terms; identify third-party material and its license. See [NOTICE](NOTICE) and [Code of Conduct](CODE_OF_CONDUCT.md).
