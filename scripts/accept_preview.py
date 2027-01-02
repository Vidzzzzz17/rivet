"""Acceptance test a locally built, checksummed Rivet preview.

No network installation, global environment changes, or source checkout imports.
This tests package integrity, not publisher authenticity or signing.
"""
from __future__ import annotations

import argparse
import base64
import csv
from email import policy
from email.parser import BytesParser
import io
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat
from zipfile import ZipFile
import subprocess
import sys
import tempfile


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha256(path):
    with path.open("rb") as stream:
        result = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
        return result.hexdigest()


MAX_FILE = 64 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:(?:a|b|rc)[0-9]+)?")


def validate_wheel(wheel, version):
    """Verify this project's wheel identity, license and complete RECORD."""
    dist = f"rivet_lang-{version}.dist-info"
    record = f"{dist}/RECORD"
    require(wheel.name == f"rivet_lang-{version}-py3-none-any.whl",
            "Unexpected wheel filename/version")
    with ZipFile(wheel) as archive:
        members = archive.infolist()
        names = [m.filename for m in members]
        require(0 < len(names) <= 512 and len({n.casefold() for n in names}) == len(names),
                "Duplicate, colliding or excessive wheel entries")
        require(sum(m.file_size for m in members) <= MAX_TOTAL, "Oversized wheel")
        for member in members:
            name = member.filename
            require(not member.is_dir() and not stat.S_ISLNK(member.external_attr >> 16)
                    and 0 <= member.file_size <= MAX_FILE
                    and all(re.fullmatch(r"[A-Za-z0-9_.-]+", part) and part not in (".", "..")
                            for part in name.split("/")),
                    "Unsafe wheel member")
        require({record, f"{dist}/METADATA", f"{dist}/WHEEL",
                 f"{dist}/licenses/LICENSE", f"{dist}/licenses/NOTICE"} <= set(names),
                "Wheel omits metadata or license notices")
        metadata = BytesParser(policy=policy.default).parsebytes(archive.read(f"{dist}/METADATA"), headersonly=True)
        require(not metadata.defects and metadata.get_all("Name") == ["rivet-lang"]
                and metadata.get_all("Version") == [version]
                and metadata.get_all("License-Expression") == ["Apache-2.0"]
                and not metadata.get_all("Requires-Dist"), "Wheel identity, license or dependencies differ")
        wheel_meta = BytesParser(policy=policy.default).parsebytes(archive.read(f"{dist}/WHEEL"), headersonly=True)
        require(not wheel_meta.defects and wheel_meta.get_all("Root-Is-Purelib") == ["true"]
                and wheel_meta.get_all("Tag") == ["py3-none-any"], "Unexpected wheel platform tag")
        rows = csv.reader(io.StringIO(archive.read(record).decode("utf-8"), newline=""))
        seen = set()
        for row in rows:
            require(len(row) == 3 and row[0] in names and row[0] not in seen,
                    "Invalid or duplicate wheel RECORD entry")
            name, digest, size = row
            seen.add(name)
            if name == record:
                require(not digest and not size, "Invalid RECORD self-entry")
            else:
                data = archive.read(name)
                expected = "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
                require(digest == expected and size == str(len(data)), f"Wheel RECORD mismatch: {name}")
        require(seen == set(names), "Incomplete wheel RECORD")


def inspect_package(package, *, expected_version=None, expected_platform=None):
    manifest_path = package / "manifest.json"
    sums = package / "SHA256SUMS"
    for path in (manifest_path, sums):
        require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 1024 * 1024,
                "Missing or oversized package metadata")
    def no_duplicate_keys(items):
        result = {}
        for key, value in items:
            require(key not in result, "Duplicate manifest key")
            result[key] = value
        return result

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"), object_pairs_hook=no_duplicate_keys)
    require(isinstance(manifest, dict), "Invalid package manifest")
    version = manifest.get("rivet")
    require(isinstance(version, str) and VERSION.fullmatch(version)
            and (expected_version is None or version == expected_version), "Unexpected package version")
    require(manifest.get("preview") is True and manifest.get("signed") is False,
            "Expected an explicitly unsigned preview")
    # Local acceptance defaults to the actual host. The read-only release
    # collector supplies a fixed, trusted CI matrix platform instead.
    system, machine = expected_platform or (platform.system(), platform.machine())
    require(manifest.get("system") == system
            and manifest.get("machine") == machine, "Package platform mismatch")
    assets = manifest.get("assets")
    require(isinstance(assets, list) and 0 < len(assets) <= 256, "Invalid asset list")
    names = set()
    checksums = []
    total = 0
    for asset in assets:
        require(isinstance(asset, dict) and set(asset) == {"name", "bytes", "sha256"}, "Invalid asset record")
        name = asset["name"]
        require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", name)
                and not name.endswith(".")
                and name.split(".")[0].upper() not in {"CON", "PRN", "AUX", "NUL",
                    *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
                and name.casefold() not in ("manifest.json", "sha256sums"), "Invalid asset name")
        require(name.casefold() not in names, "Duplicate or colliding asset name")
        names.add(name.casefold())
        path = package / name
        require(path.is_file() and not path.is_symlink(), f"Missing regular asset: {name}")
        require(type(asset["bytes"]) is int and 0 < asset["bytes"] <= MAX_FILE
                and path.stat().st_size == asset["bytes"], f"Wrong asset size: {name}")
        total += asset["bytes"]
        require(total <= MAX_TOTAL, "Oversized package")
        require(isinstance(asset["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", asset["sha256"])
                and sha256(path) == asset["sha256"], f"Checksum mismatch: {name}")
        checksums.append(f"{asset['sha256']}  {name}\n")
    require(sums.read_text(encoding="utf-8") == "".join(checksums),
            "Checksum listing and manifest differ")
    require({p.name.casefold() for p in package.iterdir()} == names | {"manifest.json", "sha256sums"},
            "Unexpected package contents")
    wheels = [package / a["name"] for a in assets if a["name"].endswith(".whl")]
    require(len(wheels) == 1, "Expected exactly one wheel")
    validate_wheel(wheels[0], version)
    return manifest, wheels[0]


def accept(package, cc=None):
    package = package.resolve(strict=True)
    from rivet import __version__
    manifest, wheel = inspect_package(package, expected_version=__version__)
    env = dict(os.environ)
    for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "__PYVENV_LAUNCHER__"):
        env.pop(name, None)
    env["PIP_NO_INDEX"] = "1"
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    suffix = ".exe" if os.name == "nt" else ""
    with tempfile.TemporaryDirectory(prefix="rivet-accept-") as tmp:
        root = Path(tmp)
        isolated = root / "isolated"
        # Start a separate interpreter process to avoid importing the source tree.
        def run(*args, code=0, contains=None, expected=None, env_overrides=None):
            proc = subprocess.run([str(arg) for arg in args], cwd=root,
                                  env={**env, **(env_overrides or {})}, capture_output=True, text=True, timeout=180)
            require(proc.returncode == code, f"{args[0]}: exit {proc.returncode}, expected {code}\n{proc.stdout}\n{proc.stderr}")
            if contains is not None:
                require(contains in proc.stdout + proc.stderr, f"Missing diagnostic: {contains}")
            if expected is not None:
                require(proc.stdout.splitlines() == expected, f"Wrong output: {proc.stdout!r}")
            return proc.stdout
        run(sys.executable, "-I", "-m", "venv", isolated)
        bin_dir = isolated / ("Scripts" if os.name == "nt" else "bin")
        py = bin_dir / ("python.exe" if os.name == "nt" else "python")
        rivet = bin_dir / ("rivet" + suffix)
        project = bin_dir / ("rivet-project" + suffix)
        run(py, "-I", "-m", "pip", "install", "--no-deps", "--no-index", wheel)
        run(rivet, "--version", contains=manifest["rivet"])
        run(py, "-I", "-c", "import pathlib,rivet,sys; p=pathlib.Path(rivet.__file__).resolve(); assert p.is_relative_to(pathlib.Path(sys.prefix).resolve()), p")
        workspace = root / "example"
        def project_run(*args, **kwargs):
            return run(project, "--root", workspace, *args, **kwargs)
        project_run("init", "--name", "example", "--template", "module")
        project_run("check")
        project_run("verify")
        build = ["build"] + (["--cc", cc] if cc else [])
        project_run(*build)
        executable = workspace / "build" / ("example" + suffix)
        baseline = workspace / "build" / ("baseline" + suffix)
        run(executable, expected=["42"])
        project_run(*build, code=1, contains="Output already exists")
        executable.rename(baseline)
        math = workspace / "src" / "math.rvt"
        original = math.read_text(encoding="utf-8")
        changed = original.replace("value * 2", "value * 3")
        require(changed != original, "Module starter changed; update acceptance fixture")
        initial_lock = (workspace / "rivet.lock").read_bytes()
        math.write_text(changed, encoding="utf-8")
        status = json.loads(project_run("status", "--json"))
        require(status["lock"] == "stale" and not status["output_exists"], "Expected stale lock and no output")
        project_run("verify", code=1, contains="stale")
        project_run(*build, code=1, contains="stale")
        require(not executable.exists() and (workspace / "rivet.lock").read_bytes() == initial_lock,
                "Rejected build mutated output or lock")
        project_run("lock", "--update")
        project_run("verify")
        project_run(*build)
        run(executable, expected=["63"])
        run(baseline, expected=["42"])
        # Verify actual shipped native examples, not the source directly.
        for name, expected in (
            ("static-traits", ["42", "18"]),
            ("atomic-pair", ["1", "0", "20000", "true", "42"]),
            ("parallel-map", ["12", "121", "4", "16"]),
            ("resolve-host", ["true", "true"]),
            ("foreign-project", ["2", "42"]),
            ("split-views", ["42", "2", "2", "12", "30"]),
            ("partial-members", ["payload", "header", "8", "restored"]),
            ("nested-partial", ["body", "meta", "header", "restored"]),
        ):
            run(package / ("rivet-" + name + suffix), expected=expected)
        from .accept_systems import accept_systems
        accept_systems(root, package, suffix, run, rivet, cc)
    print(f"PASS: Rivet {manifest['rivet']}, {len(manifest['assets'])} asset hashes, "
          "offline clean install, native module build 42, stale-lock rejection, rebuild 63, "
          "preserved original binary 42, eight shipped native examples.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--cc", help="Optional local GCC-compatible C compiler")
    args = parser.parse_args()
    accept(args.package, args.cc)


if __name__ == "__main__":
    main()
