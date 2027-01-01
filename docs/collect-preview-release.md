# Preparing the next unsigned preview

The repository's historical Alpha 30 publisher is deliberately pinned to
that release. New alpha artifacts can instead be **collected for review**
with the read-only collector. It does not create or change a release, tag,
or repository setting and never runs a downloaded executable or wheel.

From the exact successfully tested main checkout, with the GitHub CLI
authenticated for read access:

```sh
python -m scripts.collect_preview_release \
  --commit <exact-main-commit> \
  --ci-run <successful-main-push-ci-run-id> \
  --codeql-run <successful-main-push-codeql-run-id> \
  --output preview-review
```

The collector refuses a stale checkout, a pull-request workflow, a failed
or incomplete job, a wrong repository or platform, and an existing output
directory. It requires the four platform artifacts from that exact main
CI run and the successful CodeQL run from the same commit. It verifies
the GitHub archive digests, bounded exact member lists, all inner asset
hashes, unsigned preview identity and complete wheel RECORD/license.
Native examples retain executable permissions in the platform ZIPs.

The output contains four platform ZIPs, the canonical compiler wheel,
RELEASE-MANIFEST.json and SHA256SUMS. The manifest binds the source and
both workflow IDs to the assets. Compare the checksums and inspect the
manifest before any separate release publication. The current matrix
expects Alpha 51's 39 payloads; future preview asset list changes must
be reviewed alongside the collector. Integrity is not publisher signing,
and this is not a production-release or general Rust-performance claim.
