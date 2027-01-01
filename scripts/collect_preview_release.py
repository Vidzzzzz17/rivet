"""Collect an unsigned preview from exact successful main-branch CI.

Read-only GitHub API access. Never creates a tag, releases, or executes any
downloaded compiler or executable. Publisher review remains a separate step.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from rivet import __version__
from scripts.accept_preview import inspect_package, require, sha256, MAX_FILE, MAX_TOTAL

REPO = "Vidzzzzz17/rivet"
PREFIX = "rivet-native-preview-"
MATRIX = {
    "ubuntu-latest-py3.12": ("Linux", "x86_64", "3.12", "ubuntu-latest, 3.12", ".so"),
    "ubuntu-22.04-py3.9": ("Linux", "x86_64", "3.9", "ubuntu-22.04, 3.9", ".so"),
    "windows-latest-py3.12": ("Windows", "AMD64", "3.12", "windows-latest, 3.12", ".dll"),
    "macos-latest-py3.12": ("Darwin", "arm64", "3.12", "macos-latest, 3.12", ".dylib"),
}
DEMOS = ("parallel", "copy-cli", "recoverable-file", "tcp-client", "data-generics",
         "vectors", "bulk-vectors", "numerics", "borrowed-returns", "math",
         "tcp-server", "explicit-lifetimes", "foreign-scalar", "generic-bounds",
         "static-traits", "disjoint-borrows", "tcp-ipv6-server", "reference-returns",
         "stream-copy", "tcp-stream", "tcp-listener", "split-views", "replace-owned",
         "atomic-pair", "parallel-map", "resolve-host", "borrow-ranges",
         "foreign-bytes", "foreign-spans", "foreign-project", "module-traits", "udp-client", "partial-members", "nested-partial")


def expected_names(key, version):
    system, _, _, _, lib = MATRIX[key]
    ext = ".exe" if system == "Windows" else ""
    executables = {f"rivet-{name}{ext}" for name in DEMOS}
    wheel = f"rivet_lang-{version}-py3-none-any.whl"
    return executables, executables | {wheel, "rivet-checked"+lib,
                     "rivet-checked.h", "rivet-checked-spans"+lib,
                     "rivet-checked-spans.h", "manifest.json", "SHA256SUMS"}


def validate_run(run, commit, *, codeql=False):
    name, path = ("CodeQL", ".github/workflows/codeql.yml") if codeql else ("Rivet CI", ".github/workflows/ci.yml")
    require(run.get("name") == name and run.get("path") == path
            and run.get("event") == "push" and run.get("head_branch") == "main"
            and run.get("head_sha") == commit and run.get("status") == "completed"
            and run.get("conclusion") == "success"
            and (run.get("head_repository") or {}).get("full_name") == REPO,
            "Invalid or unsuccessful exact main workflow")


def validate_jobs(response, *, codeql=False):
    names = {"Analyze Python compiler"} if codeql else {f"language ({m[3]})" for m in MATRIX.values()}
    jobs = response.get("jobs") or []
    require(response.get("total_count") == len(names) and len(jobs) == len(names)
            and {j.get("name") for j in jobs} == names
            and all(j.get("status") == "completed" and j.get("conclusion") == "success" for j in jobs),
            "Required workflow jobs did not all succeed")


def validate_artifacts(response):
    expected = {PREFIX + k for k in MATRIX}
    rows = response.get("artifacts") or []
    require(response.get("total_count") == len(expected) and len(rows) == len(expected)
            and {r.get("name") for r in rows} == expected
            and len({r.get("id") for r in rows}) == len(expected), "Unexpected or missing CI artifacts")
    for row in rows:
        require(type(row.get("id")) is int and row["id"] > 0 and row.get("expired") is False
                and isinstance(row.get("digest"), str) and re.fullmatch(r"sha256:[0-9a-f]{64}", row["digest"])
                and type(row.get("size_in_bytes")) is int and 0 < row["size_in_bytes"] <= MAX_TOTAL,
                "Invalid CI artifact identity or digest")
    return rows


def read_archive(archive, folder, key, version, digest):
    require(archive.is_file() and not archive.is_symlink()
            and 0 < archive.stat().st_size <= MAX_TOTAL and "sha256:" + sha256(archive) == digest,
            "CI archive digest or size mismatch")
    execs, names = expected_names(key, version)
    with ZipFile(archive) as z:
        infos = z.infolist()
        require(len(infos) == len(names) and {m.filename for m in infos} == names
                and sum(m.file_size for m in infos) <= MAX_TOTAL,
                "Unexpected, missing or duplicate archive entries")
        for m in infos:
            require(not m.is_dir() and not stat.S_ISLNK(m.external_attr >> 16)
                    and 0 < m.file_size <= MAX_FILE, "Unsafe artifact member")
        folder.mkdir(exist_ok=False)
        for m in infos:
            with z.open(m) as src, (folder / m.filename).open("xb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
    system, machine, python, _, _ = MATRIX[key]
    manifest, wheel = inspect_package(folder, expected_version=version, expected_platform=(system, machine))
    require(isinstance(manifest.get("python"), str) and manifest["python"].startswith(python + "."),
            "Artifact Python version mismatch")
    return manifest, wheel, execs


def pack(path, folder, executable_names):
    with ZipFile(path, "x", compression=ZIP_DEFLATED) as z:
        for source in sorted(folder.iterdir()):
            info = ZipInfo(source.name, (2025, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | (0o755 if source.name in executable_names else 0o644)) << 16
            z.writestr(info, source.read_bytes(), compress_type=ZIP_DEFLATED)
    with ZipFile(path) as z:
        require(z.testzip() is None and all(hashlib.sha256(z.read(p.name)).hexdigest() == sha256(p)
                                           for p in folder.iterdir()), "Repacked archive mismatch")


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", path], timeout=60))


def download(row, path):
    with path.open("xb") as stream:
        subprocess.run(["gh", "api", f"repos/{REPO}/actions/artifacts/{row['id']}/zip"],
                       stdout=stream, check=True, timeout=120)


def records(folder):
    return [{"name": p.name, "bytes": p.stat().st_size, "sha256": sha256(p)}
            for p in sorted(folder.iterdir())]


def collect(commit, ci_run, codeql_run, output):
    require(re.fullmatch(r"[0-9a-f]{40}", commit) and re.fullmatch(r"[0-9]{1,20}", ci_run)
            and re.fullmatch(r"[0-9]{1,20}", codeql_run)
            and ci_run != codeql_run and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+a[0-9]+", __version__),
            "Expected an exact alpha source and distinct workflow IDs")
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, timeout=10).strip() == commit,
            "Checkout differs from requested source")
    require(not subprocess.check_output(["git", "status", "--porcelain"], text=True, timeout=10).strip(),
            "Checkout must be clean for release collection")
    require(api(f"repos/{REPO}/git/ref/heads/main")["object"]["sha"] == commit, "Main advanced")
    for number, is_codeql in ((ci_run, False), (codeql_run, True)):
        base = f"repos/{REPO}/actions/runs/{number}"
        validate_run(api(base), commit, codeql=is_codeql)
        validate_jobs(api(base + "/jobs?per_page=100"), codeql=is_codeql)
    rows = validate_artifacts(api(f"repos/{REPO}/actions/runs/{ci_run}/artifacts?per_page=100"))
    require(not output.exists() and not output.is_symlink(), "Output already exists")
    with tempfile.TemporaryDirectory(prefix="rivet-release-collect-") as temp:
        root = Path(temp)
        staged = root / "output"
        staged.mkdir()
        platforms = []
        for row in sorted(rows, key=lambda r: r["name"]):
            key = row["name"][len(PREFIX):]
            archive = root / (key + ".zip")
            download(row, archive)
            folder = root / key
            manifest, wheel, execs = read_archive(archive, folder, key, __version__, row["digest"])
            name = f"rivet-{__version__}-{key}.zip"
            pack(staged / name, folder, execs)
            if key == "ubuntu-latest-py3.12":
                shutil.copyfile(wheel, staged / wheel.name)
            platforms.append({"archive": name, "system": manifest["system"], "machine": manifest["machine"],
                              "python": manifest["python"], "ci_artifact_id": row["id"],
                              "ci_artifact_sha256": row["digest"]})
        meta = {"version": __version__, "tag": "v" + __version__, "commit": commit, "ci_run": ci_run,
                "codeql_run": codeql_run, "preview": True, "signed": False, "platforms": platforms,
                "assets": records(staged)}
        (staged / "RELEASE-MANIFEST.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        (staged / "SHA256SUMS").write_text("".join(f"{r['sha256']}  {r['name']}\n" for r in records(staged)),
                                           encoding="utf-8")
        require(api(f"repos/{REPO}/git/ref/heads/main")["object"]["sha"] == commit, "Main advanced during collection")
        output.mkdir(exist_ok=False)
        for source in staged.iterdir():
            with source.open("rb") as src, (output / source.name).open("xb") as dst:
                shutil.copyfileobj(src, dst)
        require(records(output) == records(staged), "Output copy mismatch")
    print(f"Prepared {len(records(output))} unsigned release files for review; no release or tag created.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--ci-run", required=True)
    parser.add_argument("--codeql-run", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    collect(args.commit, args.ci_run, args.codeql_run, args.output)


if __name__ == "__main__":
    main()
