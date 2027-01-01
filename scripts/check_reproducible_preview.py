"""Compare complete preview outputs from independent clean source snapshots.

A same-host/toolchain check, not a general reproducible-build or signing claim.
Run with Python 3.12+ and the local setuptools/wheel build tools installed.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
from zipfile import ZipFile

from scripts.accept_preview import inspect_package, require

EPOCH = "1735689600"


def file_hashes(directory):
    result = {}
    for file in sorted(directory.iterdir()):
        require(file.is_file() and not file.is_symlink(), f"Unexpected output: {file.name}")
        result[file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
    return result


def pe_timestamp(path):
    """Report the PE/COFF header timestamp without changing the artifact."""
    with path.open("rb") as stream:
        head = stream.read(64)
        if len(head) != 64 or head[:2] != b"MZ":
            return None
        offset = struct.unpack_from("<I", head, 60)[0]
        stream.seek(offset)
        header = stream.read(12)
        if len(header) != 12 or header[:4] != b"PE\0\0":
            return None
        return struct.unpack_from("<I", header, 8)[0]


def main():
    repo = Path(__file__).resolve().parents[1]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True,
                                       timeout=20).strip()
    compiler = next((p for name in ("clang", "gcc", "cc") if (p := shutil.which(name))), None)
    require(compiler is not None, "Local C compiler required")
    print("Source:", revision)
    print("Host:", platform.platform(), platform.machine(), "Python", sys.version.split()[0])
    for package in ("setuptools", "wheel"):
        print(package, importlib.metadata.version(package))
    print("Toolchain:", subprocess.check_output([compiler, "--version"], text=True, timeout=20).splitlines()[0])
    with tempfile.TemporaryDirectory(prefix="rivet-reproduce-") as tmp:
        root = Path(tmp)
        archive = root / "source.zip"
        with archive.open("wb") as stream:
            subprocess.run(["git", "archive", "--format=zip", revision], cwd=repo,
                           stdout=stream, check=True, timeout=60)
        results = []
        for index, seed in enumerate(("0", "1234")):
            # Different absolute paths and deterministic but different hash seeds.
            source = root / ("short" if index == 0 else "independent-long-checkout")
            source.mkdir()
            with ZipFile(archive) as zipped:
                zipped.extractall(source)  # Archive generated from trusted exact Git revision.
            output = root / f"package-{index}"
            env = dict(os.environ, SOURCE_DATE_EPOCH=EPOCH, PYTHONHASHSEED=seed,
                       PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
            for name in ("PYTHONHOME", "PYTHONPATH"):
                env.pop(name, None)
            result = subprocess.run([sys.executable, "-m", "scripts.package_preview", "--offline",
                                     "--output", str(output)], cwd=source, env=env,
                                    capture_output=True, text=True, timeout=300)
            require(result.returncode == 0, result.stdout + "\n" + result.stderr)
            manifest, _ = inspect_package(output)
            results.append(file_hashes(output))
            print(f"Build {index + 1}: {len(manifest['assets'])} verified payloads, hash seed {seed}")
        names = set(results[0]) | set(results[1])
        different = sorted(name for name in names if results[0].get(name) != results[1].get(name))
        for name in different:
            if name.endswith((".exe", ".dll")) and all(name in r for r in results):
                stamps = [pe_timestamp(root / f"package-{i}" / name) for i in range(2)]
                print(f"PE header timestamp {name}: {stamps[0]} vs {stamps[1]}")
        require(not different, "Non-identical package files: " + ", ".join(different))
        print(f"PASS: {len(names)} byte-identical files, including native binaries, wheel, "
              "manifest and checksums, on this host/toolchain.")


if __name__ == "__main__":
    main()
