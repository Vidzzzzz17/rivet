"""Acceptance test a locally built, checksummed Rivet preview.

No network installation, global environment changes, or source checkout imports.
This tests package integrity, not publisher authenticity or signing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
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


def inspect_package(package):
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    assets = manifest["assets"]
    names = set()
    checksums = []
    for asset in assets:
        name = asset["name"]
        require(isinstance(name, str) and name not in ("", ".", "..", "manifest.json", "SHA256SUMS")
                and "/" not in name and "\\" not in name and ":" not in name,
                "Invalid asset name")
        require(name.casefold() not in names, "Duplicate or colliding asset name")
        names.add(name.casefold())
        path = package / name
        require(path.is_file() and not path.is_symlink(), f"Missing regular asset: {name}")
        require(path.stat().st_size == asset["bytes"], f"Wrong asset size: {name}")
        require(sha256(path) == asset["sha256"], f"Checksum mismatch: {name}")
        checksums.append(f"{asset['sha256']}  {name}\n")
    require((package / "SHA256SUMS").read_text(encoding="utf-8") == "".join(checksums),
            "Checksum listing and manifest differ")
    require({p.name.casefold() for p in package.iterdir()} == names | {"manifest.json", "sha256sums"},
            "Unexpected package contents")
    wheels = [package / a["name"] for a in assets if a["name"].endswith(".whl")]
    require(len(wheels) == 1, "Expected exactly one wheel")
    return manifest, wheels[0]


def accept(package, cc=None):
    package = package.resolve(strict=True)
    manifest, wheel = inspect_package(package)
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
        def run(*args, code=0, contains=None, expected=None):
            proc = subprocess.run([str(arg) for arg in args], cwd=root,
                                  env=env, capture_output=True, text=True, timeout=180)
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
        ):
            run(package / ("rivet-" + name + suffix), expected=expected)
    print(f"PASS: Rivet {manifest['rivet']}, {len(manifest['assets'])} asset hashes, "
          "offline clean install, native module build 42, stale-lock rejection, rebuild 63, "
          "preserved original binary 42, six shipped native examples.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--cc", help="Optional local GCC-compatible C compiler")
    args = parser.parse_args()
    accept(args.package, args.cc)


if __name__ == "__main__":
    main()
