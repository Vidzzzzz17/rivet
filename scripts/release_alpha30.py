"""Publish precisely one verified, unsigned Rivet alpha from trusted main CI."""
from __future__ import annotations

from email import policy
from email.parser import BytesParser
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

VERSION = "1.2.0a30"
TAG = "v" + VERSION
REPO = "Vidzzzzz17/rivet"
BASE = "034b68bddce8f1c8fd306024e4a2cef529068699"
SOURCE = "e85a75a8b1bb28caad6aa008f7d510d25ae8e6a6"
SOURCE_RUN = "53130129550"
RECOVERY_FILES = {".github/workflows/publish-alpha30.yml", "scripts/release_alpha30.py", "tests/test_release_alpha30.py"}
WHEEL = f"rivet_lang-{VERSION}-py3-none-any.whl"
MATRIX = {
    "ubuntu-latest-py3.12": ("Linux", "3.12", "ubuntu-latest, 3.12", ".so"),
    "ubuntu-22.04-py3.9": ("Linux", "3.9", "ubuntu-22.04, 3.9", ".so"),
    "windows-latest-py3.12": ("Windows", "3.12", "windows-latest, 3.12", ".dll"),
    "macos-latest-py3.12": ("Darwin", "3.12", "macos-latest, 3.12", ".dylib"),
}
PREFIX = "rivet-native-preview-"
DEMOS = ("parallel", "copy-cli", "recoverable-file", "tcp-client", "data-generics",
         "vectors", "bulk-vectors", "numerics", "borrowed-returns", "math",
         "tcp-server", "explicit-lifetimes", "foreign-scalar")
MAX_FILE = 64 * 1024 * 1024
MAX_ARCHIVE = 256 * 1024 * 1024
OUTPUT = Path("release-upload")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(*args):
    return subprocess.check_output(args, timeout=120).decode().strip()


def api(path):
    return json.loads(run("gh", "api", path))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def records(files):
    return [
        {"name": name, "bytes": len(data), "sha256": sha(data)}
        for name, data in sorted(files.items())
    ]


def sums(rows):
    return "".join(f"{r['sha256']}  {r['name']}\n" for r in rows).encode()


def read_archive(path, key):
    system, py, _, library_suffix = MATRIX[key]
    ext = ".exe" if system == "Windows" else ""
    executable_names = {f"rivet-{name}{ext}" for name in DEMOS}
    payload_names = executable_names | {WHEEL, f"rivet-checked{library_suffix}", "rivet-checked.h"}
    wanted = payload_names | {"manifest.json", "SHA256SUMS"}
    require(path.stat().st_size <= MAX_ARCHIVE, "Oversized CI artifact")
    with ZipFile(path) as z:
        members = z.infolist()
        require(len(members) == len(wanted) and {m.filename for m in members} == wanted,
                f"Unexpected, duplicate, or missing files in {key}")
        require(sum(m.file_size for m in members) <= MAX_ARCHIVE, "Oversized uncompressed archive")
        for m in members:
            require(0 < m.file_size <= MAX_FILE and not stat.S_ISLNK(m.external_attr >> 16),
                    f"Unsafe archive file: {m.filename}")
        files = {m.filename: z.read(m) for m in members}
    manifest = json.loads(files["manifest.json"])
    require(manifest.get("rivet") == VERSION and manifest.get("system") == system
            and manifest.get("python", "").startswith(py + ".")
            and manifest.get("signed") is False and manifest.get("preview") is True
            and re.fullmatch(r"[a-zA-Z0-9_-]{1,30}", manifest.get("machine", "")),
            "CI manifest version/platform mismatch")
    expected = records({name: files[name] for name in payload_names})
    assets = manifest.get("assets")
    require(isinstance(assets, list) and sorted(assets, key=lambda row: row["name"]) == expected,
            "CI manifest payload size/hash mismatch")
    require(files["SHA256SUMS"].replace(b"\r\n", b"\n") == sums(expected),
            "CI checksum file mismatch")
    with ZipFile(io.BytesIO(files[WHEEL])) as wheel:
        meta = f"rivet_lang-{VERSION}.dist-info/METADATA"
        require(meta in wheel.namelist() and wheel.getinfo(meta).file_size < 1024 * 1024,
                "Missing/oversized wheel metadata")
        validate_metadata(wheel.read(meta))
        require(all(any(n.endswith("/" + name) for n in wheel.namelist())
                    for name in ("LICENSE", "NOTICE")), "Wheel omits LICENSE or NOTICE")
    return files, executable_names, manifest


def validate_metadata(data):
    # Wheel metadata is an RFC-style header block; Windows emits CRLF.
    # Check exact field cardinality and value, not platform-specific newlines.
    metadata = BytesParser(policy=policy.default).parsebytes(data, headersonly=True)
    require(not metadata.defects and metadata.get_all("Name") == ["rivet-lang"]
            and metadata.get_all("Version") == [VERSION]
            and metadata.get_all("License-Expression") == ["Apache-2.0"],
            "Wheel metadata identity, version or license mismatch")


def current_commit():
    head = os.environ["HEAD_SHA"]
    require(os.environ.get("GH_REPO") == REPO and re.fullmatch("[0-9a-f]{40}", head),
            "Invalid release repository or commit")
    recovery = os.environ.get("RECOVERY_COMMIT", "")
    actual = run("git", "rev-parse", "HEAD")
    require(head == SOURCE and os.environ.get("RUN_ID") == SOURCE_RUN,
            "Recovery must still publish precisely the verified Alpha 30 source and CI run")
    require(re.fullmatch("[0-9a-f]{40}", recovery) and actual == recovery,
            "Checkout differs from recovery workflow commit")
    require(run("git", "rev-parse", "HEAD^") == SOURCE,
            "Recovery must immediately follow the verified source commit")
    changed = set(run("git", "diff", "--name-only", SOURCE, recovery).splitlines())
    require(changed == RECOVERY_FILES, "Recovery modified files outside the release validator")
    require(api(f"repos/{REPO}/git/ref/heads/main")["object"]["sha"] == recovery,
            "Main advanced; refusing stale release")
    return head


def release_exists():
    # Listing first and checking all pages avoids treating auth/network errors as 404s.
    raw = run("gh", "api", "--paginate", f"repos/{REPO}/releases?per_page=100",
              "--jq", ".[].tag_name")
    return TAG in raw.splitlines()


def check_no_conflict():
    require(not release_exists(), f"{TAG} release or draft already exists; refusing overwrite")
    tags = run("git", "ls-remote", "--tags", "origin", f"refs/tags/{TAG}", f"refs/tags/{TAG}^{{}}")
    require(not tags, f"{TAG} tag already exists; refusing overwrite")


def check_run():
    import tomllib  # Release runner uses Python 3.11+; metadata tests also run on 3.9.
    head = current_commit()
    marker = json.loads(Path(".github/releases/alpha30.json").read_text())
    require(marker == {"version": VERSION, "tag": TAG, "kind": "unsigned-alpha-prerelease",
                       "base": BASE}, "Release intent mismatch")
    require(run("git", "rev-parse", head + "^") == BASE,
            "Not the single release-intent introduction commit")
    require(tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"] == VERSION,
            "Package version differs from release intent")
    number = os.environ["RUN_ID"]
    require(re.fullmatch(r"[0-9]{1,20}", number), "Invalid CI run ID")
    workflow = api(f"repos/{REPO}/actions/runs/{number}")
    require(workflow["name"] == "Rivet CI" and workflow["path"] == ".github/workflows/ci.yml"
            and workflow["event"] == "push" and workflow["head_branch"] == "main"
            and workflow["head_sha"] == head and workflow["status"] == "completed"
            and workflow["conclusion"] == "success"
            and workflow["head_repository"]["full_name"] == REPO,
            "Untrusted or unsuccessful CI run")
    jobs = api(f"repos/{REPO}/actions/runs/{number}/jobs?per_page=100")
    names = {f"language ({m[2]})" for m in MATRIX.values()}
    require(jobs["total_count"] == len(names) and {j["name"] for j in jobs["jobs"]} == names
            and all(j["status"] == "completed" and j["conclusion"] == "success" for j in jobs["jobs"]),
            "All four native CI jobs must succeed")
    response = api(f"repos/{REPO}/actions/runs/{number}/artifacts?per_page=100")
    expected = {PREFIX + key for key in MATRIX}
    rows = response["artifacts"]
    require(response["total_count"] == len(expected) and {r["name"] for r in rows} == expected,
            "Unexpected or missing CI artifact")
    require(all(not r["expired"] and re.fullmatch(r"sha256:[0-9a-f]{64}", r["digest"] or "")
                and 0 < r["size_in_bytes"] <= MAX_ARCHIVE for r in rows),
            "Missing artifact integrity metadata")
    check_no_conflict()
    return head, number, rows


def write_platform_zip(path, files, executable_names):
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as z:
        for name, data in sorted(files.items()):
            info = ZipInfo(name, date_time=(2025, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | (0o755 if name in executable_names else 0o644)) << 16
            z.writestr(info, data, compress_type=ZIP_DEFLATED)
    with ZipFile(path) as z:
        require(z.testzip() is None and {n: z.read(n) for n in z.namelist()} == files,
                "Repacked archive integrity failure")


def collect():
    head, number, rows = check_run()
    OUTPUT.mkdir(exist_ok=False)
    temporary = Path("release-ci-artifact.zip")
    platforms = []
    for row in sorted(rows, key=lambda r: r["name"]):
        key = row["name"][len(PREFIX):]
        with temporary.open("xb") as f:
            subprocess.run(["gh", "api", f"repos/{REPO}/actions/artifacts/{int(row['id'])}/zip"],
                           stdout=f, check=True, timeout=120)
        require(temporary.stat().st_size <= MAX_ARCHIVE, "Oversized downloaded artifact")
        require("sha256:" + sha(temporary.read_bytes()) == row["digest"], "CI archive digest mismatch")
        files, executables, manifest = read_archive(temporary, key)
        temporary.unlink()
        archive = f"rivet-{VERSION}-{key}.zip"
        write_platform_zip(OUTPUT / archive, files, executables)
        if key == "ubuntu-latest-py3.12":
            (OUTPUT / WHEEL).write_bytes(files[WHEEL])
        platforms.append({"archive": archive, "system": manifest["system"], "machine": manifest["machine"],
                          "python": manifest["python"], "ci_artifact_sha256": row["digest"],
                          "ci_artifact_id": row["id"]})
    payload = records({p.name: p.read_bytes() for p in OUTPUT.iterdir()})
    release_manifest = {"version": VERSION, "tag": TAG, "commit": head, "ci_run": number,
                        "preview": True, "signed": False, "platforms": platforms, "assets": payload}
    (OUTPUT / "RELEASE-MANIFEST.json").write_text(json.dumps(release_manifest, indent=2) + "\n")
    (OUTPUT / "SHA256SUMS").write_bytes(sums(records({p.name: p.read_bytes() for p in OUTPUT.iterdir()})))


def publish():
    head = current_commit()
    check_no_conflict()
    release_manifest = json.loads((OUTPUT / "RELEASE-MANIFEST.json").read_text())
    require(release_manifest["commit"] == head and release_manifest["ci_run"] == os.environ["RUN_ID"],
            "Release manifest provenance changed")
    wanted = {p.name: p.read_bytes() for p in OUTPUT.iterdir()}
    require(set(wanted) == {WHEEL, "RELEASE-MANIFEST.json", "SHA256SUMS"} |
            {f"rivet-{VERSION}-{key}.zip" for key in MATRIX}, "Missing or extra upload asset")
    require(wanted["SHA256SUMS"] == sums(records({n: v for n, v in wanted.items() if n != "SHA256SUMS"})),
            "Release checksums changed")
    notes = (
        f"**Unsigned experimental alpha preview.** Not a stable production release.\n\n"
        f"Source: {head}. Successful Windows, macOS and two Linux CI jobs: "
        f"https://github.com/{REPO}/actions/runs/{os.environ['RUN_ID']}.\n\n"
        "Includes the compiler wheel, native example executables and checked library. "
        "Select your matching platform/architecture; see RELEASE-MANIFEST.json and SHA256SUMS. "
        "The compiler requires Python >=3.9 and a C toolchain for native compilation. "
        "These are not installers and are unsigned. Do not disable OS protections. "
        "Source archives are provided by the tag. See docs/RELEASE-ALPHA30.md."
    )
    subprocess.run(["gh", "release", "create", TAG, "--repo", REPO, "--draft", "--prerelease",
                    "--latest=false", "--target", head, "--title", f"Rivet {VERSION} unsigned alpha preview",
                    "--notes", notes, *[str(OUTPUT / n) for n in sorted(wanted)]],
                   check=True, timeout=180)
    draft = json.loads(run("gh", "release", "view", TAG, "--repo", REPO,
                           "--json", "isDraft,isPrerelease,tagName,targetCommitish,assets"))
    require(draft["isDraft"] and draft["isPrerelease"] and draft["tagName"] == TAG
            and draft["targetCommitish"] == head, "Draft release provenance mismatch")
    require({a["name"] for a in draft["assets"]} == set(wanted) and
            len(draft["assets"]) == len(wanted), "Draft asset names mismatch")
    directory = Path("release-verify")
    directory.mkdir(exist_ok=False)
    subprocess.run(["gh", "release", "download", TAG, "--repo", REPO, "--pattern", "*",
                    "--dir", str(directory)], check=True, timeout=180)
    require({p.name: p.read_bytes() for p in directory.iterdir()} == wanted,
            "Draft asset redownload differs from local verified bytes")
    current_commit()
    subprocess.run(["gh", "release", "edit", TAG, "--repo", REPO, "--draft=false",
                    "--prerelease", "--latest=false"], check=True, timeout=120)
    release = json.loads(run("gh", "release", "view", TAG, "--repo", REPO,
                             "--json", "isDraft,isPrerelease,tagName,url"))
    require(not release["isDraft"] and release["isPrerelease"] and release["tagName"] == TAG,
            "Published release state unexpected")
    require(run("git", "ls-remote", "origin", f"refs/tags/{TAG}").split()[0] == head,
            "Published tag points to unexpected commit")
    print(release["url"])


if __name__ == "__main__":
    require(sys.argv[1:] in (["collect"], ["publish"]), "Use collect or publish")
    (collect if sys.argv[1] == "collect" else publish)()
