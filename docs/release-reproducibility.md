# Repeating a preview build

Rivet checks the complete preview, not just the compiler wheel. The
same-host reproducibility check uses two separate exports of one exact
committed Git revision, different absolute paths and Python hash seeds,
a fixed source date, the same installed C compiler and pinned Python
package tooling. Both builds are offline once the tools are installed.

From a clean checkout with Python 3.12 and a GCC-compatible compiler:

```sh
python -m pip install --no-deps setuptools==84.2.1 wheel==0.48.0
python -m scripts.check_reproducible_preview
```

The check verifies both package manifests and payload hashes and compares
every output byte, including wheel, executable and shared-library files,
manifest and checksum listing. It prints the exact commit, platform,
Python, build-tool and compiler versions. A mismatch is a failure, not
a performance score.

On January 1, 2027, the Alpha 45 release-quality candidate
`35dec49e4a2f1dde9c00340aa204c1220b91982f` reproduced all 34 files
(32 payloads and two metadata files), on x86-64 Linux with Python 3.12.16,
GCC 14.2.0, setuptools 84.2.1 and wheel 0.48.0.

This is a same-toolchain reproducibility check. It does not establish
byte identity across different operating systems, architectures,
compiler versions or independent builders. Windows and macOS native
reproducibility, publisher signing and authenticated release provenance
remain separate gates. Run the installed-package acceptance check as
well: `python -m scripts.accept_preview dist`.
