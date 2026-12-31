"""Measure one fixed arithmetic workload; not a general language benchmark."""
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
import os

from rivet.native import build_native


def main():
    src = (Path(__file__).resolve().parents[1] / "examples" / "native.rvt").read_text(
        encoding="utf-8"
    ).replace("10000", "100000").replace("45000", "450000")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        script = root / "bench.rvt"
        script.write_text(src, encoding="utf-8")
        exe = root / ("bench.exe" if os.name == "nt" else "bench")
        start = time.perf_counter()
        build_native(src, exe)
        print(f"Native build: {time.perf_counter() - start:.6f} s")
        for label, cmd in (("VM", [sys.executable, "-m", "rivet", str(script)]),
                           ("Native", [str(exe)])):
            samples = []
            for _ in range(3):
                start = time.perf_counter()
                run = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=120)
                samples.append(time.perf_counter() - start)
                if run.stdout.splitlines() != ["450000", "true"]:
                    raise RuntimeError(f"Wrong output: {run.stdout!r}")
            print(f"{label}: {statistics.median(samples):.6f} s (median, 3 processes)")


if __name__ == "__main__":
    main()
