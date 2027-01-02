"""Optional Linux ThreadSanitizer verification of real scoped channel contention.

Run with PYTHONPATH=. python tests/native_channel_tsan.py on a host that
supports ThreadSanitizer. A sanitizer runtime failure is not a passing test.
"""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

from rivet.native import emit_c
from test_native_channels import PRODUCER, CONSUMER

def main():
    if not sys.platform.startswith("linux"):
        raise SystemExit("Linux ThreadSanitizer fixture required")
    cc=shutil.which("gcc") or shutil.which("clang")
    if not cc:
        raise SystemExit("ThreadSanitizer-capable compiler required")
    source=PRODUCER+CONSUMER+"""let c=channel_i64(8)
let p=channel_pair(&c,producer,10000,consumer,10000)
say p[0]
say p[1]
"""
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);c=root/"channel.c";exe=root/"channel"
        c.write_text(emit_c(source),encoding="utf-8")
        subprocess.run([cc,"-std=c11","-O1","-pthread","-fsanitize=thread",
                        str(c),"-o",str(exe)],check=True,timeout=60)
        result=subprocess.run([str(exe)],capture_output=True,timeout=60,
                              env={**os.environ,"TSAN_OPTIONS":"halt_on_error=1"})
        if result.returncode or result.stdout.splitlines()!=b"10000 49995000".split():
            raise RuntimeError(f"Channel ThreadSanitizer fixture failed: {result.stderr!r}")
        if b"WARNING: ThreadSanitizer" in result.stderr:
            raise RuntimeError(result.stderr.decode(errors="replace"))
    print("PASS: 10,000 ordered native channel messages under ThreadSanitizer.")

if __name__=="__main__":
    main()
