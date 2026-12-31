"""Create an unsigned, checksummed local Rivet preview distribution."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

from rivet import __version__
from rivet.native import build_native

def digest(path):
    with path.open("rb") as file:
        h=hashlib.sha256()
        for block in iter(lambda:file.read(1024*1024),b""):
            h.update(block)
        return h.hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--offline",action="store_true",help="Use installed wheel/build tools, with pip index disabled")
    args=p.parse_args()
    root=Path(__file__).resolve().parents[1]
    output=args.output.absolute()
    output.mkdir(parents=False,exist_ok=False)
    env=dict(os.environ)
    env.setdefault("SOURCE_DATE_EPOCH","1735689600")
    flags=["--no-build-isolation","--no-index"] if args.offline else []
    subprocess.run([sys.executable,"-m","pip","wheel","--no-deps",*flags,"--wheel-dir",str(output),str(root)],check=True,env=env,timeout=180)
    wheels=list(output.glob("*.whl"))
    if len(wheels)!=1:
        raise RuntimeError("Expected exactly one compiler wheel")
    extension=".exe" if os.name=="nt" else ""
    for name in ("parallel","copy_cli","recoverable_file","tcp_client"):
        src=root/"examples"/"systems"/(name+".rvt")
        build_native(src.read_text(encoding="utf-8"),output/("rivet-"+name.replace("_","-")+extension),filename=str(src))
    parallel=subprocess.run([str(output/("rivet-parallel"+extension))],capture_output=True,check=True,timeout=20)
    if parallel.stdout.splitlines()!=[b"55",b"210",b"1",b"0",b"-32768",b"4294967294",b"-3"]:
        raise RuntimeError("Packaged parallel fixture output mismatch")
    for name in ("recoverable-file","tcp-client"):
        usage=subprocess.run([str(output/("rivet-"+name+extension))],capture_output=True,timeout=20)
        if usage.returncode!=2 or not usage.stdout.startswith(b"Usage:"):
            raise RuntimeError("Packaged native utility usage check failed: "+name)
    files=[{"name":path.name,"bytes":path.stat().st_size,"sha256":digest(path)} for path in sorted(output.iterdir()) if path.is_file()]
    manifest={"rivet":__version__,"system":platform.system(),"machine":platform.machine(),"python":platform.python_version(),
              "signed":False,"preview":True,"assets":files}
    (output/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
    (output/"SHA256SUMS").write_text("".join(f"{row['sha256']}  {row['name']}\n" for row in files),encoding="utf-8")
    print(json.dumps(manifest,indent=2))
if __name__=="__main__":
    main()
