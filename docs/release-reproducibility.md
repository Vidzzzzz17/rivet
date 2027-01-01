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
a performance score. On Windows, the preview build now explicitly requests
reproducible PE linking: MSVC-targeting Clang passes `/Brepro` and disables
incremental linking, while GNU/MinGW targets use `--no-insert-timestamp`.
The check reports differing PE header timestamps on failure but never
normalizes or excludes any binary bytes. Ordinary builds without
`SOURCE_DATE_EPOCH` do not probe or change the linker flags.

On January 1, 2027, the Alpha 45 release-quality candidate
`35dec49e4a2f1dde9c00340aa204c1220b91982f` reproduced all 34 files
(32 payloads and two metadata files), on x86-64 Linux with Python 3.12.16,
GCC 14.2.0, setuptools 84.2.1 and wheel 0.48.0.

On the same day, the exact staged commit
`d202f62feb93efdf7fdb3c870b8aa4750991a55d` independently reproduced
all 34 files on both x86-64 Linux and a physical Windows 11 AMD64 PC.
The Windows test used Python 3.13.14, portable LLVM-MinGW Clang 23.1.8,
setuptools 84.2.1 and wheel 0.48.0 in an isolated workspace with no
global changes. The two Windows builds used different checkout paths
and hash seeds. CI runs this check on Linux and Windows.

This is a same-toolchain reproducibility check. It does not establish
byte identity across different operating systems, architectures,
compiler versions or independent builders. macOS native reproducibility,
publisher signing and authenticated release provenance remain separate
gates. Run the installed-package acceptance check as well:
`python -m scripts.accept_preview dist`.

The acceptance command also exercises the actual native artifacts, not only
their version or usage output. It copies 2,097,408 binary bytes with each
of the three file utilities, checks exclusive destination creation and
missing-input failure, then compiles an independent C host against the
shipped ABI header. The host tests the shipped shared library and another
built by the freshly installed compiler, including contract and overflow
traps, unchanged outputs after failures, and subsequent successful calls.
Two TCP clients exchange exact data with an ephemeral IPv4 loopback
listener, and the two shipped C import examples run to completion.
No external endpoint is contacted. This is an artifact acceptance check
for the existing ABI, not a claim of production networking or complete FFI.
