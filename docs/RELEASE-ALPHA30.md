# Rivet Alpha 30 preview release

Release v1.2.0a30 is an **unsigned experimental prerelease**, not a production
toolchain or a security guarantee. It is not designated the latest stable
release and is not uploaded to PyPI or any other package registry.

`.github/releases/alpha30.json` authorizes this particular version from the
recorded first-parent commit. Publication is automatic only for the exact
successful Rivet CI push to the default main branch that introduces this
release intent. The release job currently cannot release other versions.
It checks all four platform jobs and the current main commit, downloads
only the four artifacts from that run, and validates their outer SHA-256
digests, package manifests, names, sizes and inner file hashes. It validates
the compiler wheel's Python package metadata and bundled license files. No
downloaded program or wheel is executed in the publishing job.

Each platform ZIP contains the actual tested native example executables,
the checked library and its header, the Python compiler wheel, the build
manifest and SHA256SUMS. The canonical compiler wheel is also provided as a
separate asset. The tag provides GitHub's automatically generated source
archives. RELEASE-MANIFEST.json identifies the exact commit, CI run,
platform/architecture and artifact hashes. The archive ZIP uses executable
Unix permissions on the native examples. The release downloads are not
Windows installers, nor signed or notarized applications. The Python
compiler itself requires Python >=3.9; a supported C toolchain is required
for native compilation. The included executables do not require Python at
runtime. Choose an archive matching your platform and architecture.

Verify the published asset SHA256SUMS using a local SHA-256 utility (for
example, `sha256sum -c SHA256SUMS`) before using the files. This verifies
integrity, not publisher identity. The operating system may warn about
unsigned files; do not disable platform protections. No reproducible
binary, universal architecture, or Rust-equivalent maturity claim is made.

The release is first created as an unpublished draft. Every expected file
must be downloaded again and independently match its locally calculated
SHA-256 and size before it is published as a prerelease. A failed check
leaves a draft for maintainer inspection; the workflow does not delete,
overwrite, or automatically repair an existing release or tag. If a draft
or tag already exists, publication stops safely. To retry, inspect the
draft and run provenance and deliberately resolve the conflict before
rerunning the same successful CI-triggered release workflow. Do not edit
the release-intent marker to bypass a failed check. A subsequent version
requires a distinct reviewed release intent and publication configuration.

CI and release work use GitHub Actions hosted runners and the repository's
automatically scoped GITHUB_TOKEN; no paid signing or external service is
required. Production readiness still requires broader language soundness,
compatibility, security, signed distribution and clean-machine acceptance
testing.
