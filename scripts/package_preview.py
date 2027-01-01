"""Create an unsigned, checksummed local Rivet preview distribution."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile
import shutil
import sys

from rivet import __version__
from rivet.native import build_native, build_library, emit_library, library_suffix
from rivet.project import lock_project, verify_project, build_project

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
    # Set it for both native linker invocations and the wheel subprocess.
    # This is scoped to the packaging command, never the host environment.
    os.environ.setdefault("SOURCE_DATE_EPOCH","1735689600")
    env=dict(os.environ)
    flags=["--no-build-isolation","--no-index"] if args.offline else []
    subprocess.run([sys.executable,"-m","pip","wheel","--no-deps",*flags,"--wheel-dir",str(output),str(root)],check=True,env=env,timeout=180)
    wheels=list(output.glob("*.whl"))
    if len(wheels)!=1:
        raise RuntimeError("Expected exactly one compiler wheel")
    extension=".exe" if os.name=="nt" else ""
    for name in ("parallel","copy_cli","recoverable_file","tcp_client","data_generics","vectors","bulk_vectors","numerics","borrowed_returns","math","tcp_server","explicit_lifetimes","generic_bounds","static_traits","disjoint_borrows","tcp_ipv6_server","reference_returns","stream_copy","tcp_stream","tcp_listener","split_views","replace_owned","atomic_pair","parallel_map","resolve_host","borrow_ranges","udp_client","partial_members","nested_partial"):
        src=root/"examples"/"systems"/(name+".rvt")
        build_native(src.read_text(encoding="utf-8"),output/("rivet-"+name.replace("_","-")+extension),filename=str(src))
    adapter=root/"examples"/"systems"/"foreign_scalar.c"
    foreign_source=root/"examples"/"systems"/"foreign_scalar.rvt"
    foreign_exe=build_native(foreign_source.read_text(encoding="utf-8"),output/("rivet-foreign-scalar"+extension),
                             filename=str(foreign_source),link_c=[adapter])
    foreign=subprocess.run([str(foreign_exe)],capture_output=True,check=True,timeout=20)
    if foreign.stdout.splitlines()!=[b"42",b"5",b"true",b"7"]:
        raise RuntimeError("Packaged foreign scalar demo output mismatch")
    byte_adapter=root/"examples"/"systems"/"foreign_bytes.c"
    byte_source=root/"examples"/"systems"/"foreign_bytes.rvt"
    byte_exe=build_native(byte_source.read_text(encoding="utf-8"),output/("rivet-foreign-bytes"+extension),
                          filename=str(byte_source),link_c=[byte_adapter])
    byte_demo=subprocess.run([str(byte_exe)],capture_output=True,check=True,timeout=20)
    if byte_demo.stdout.splitlines()!=[b"2",b"42",b"0",b"21",b"21",b"0"]:
        raise RuntimeError("Packaged foreign bytes demo output mismatch")
    span_adapter=root/"examples"/"systems"/"foreign_spans.c"
    span_source=root/"examples"/"systems"/"foreign_spans.rvt"
    span_exe=build_native(span_source.read_text(encoding="utf-8"),output/("rivet-foreign-spans"+extension),
                          filename=str(span_source),link_c=[span_adapter])
    span_demo=subprocess.run([str(span_exe)],capture_output=True,check=True,timeout=20)
    if span_demo.stdout.splitlines()!=[b"42",b"true",b"3",b"7"]:
        raise RuntimeError("Packaged foreign numeric spans demo output mismatch")
    with tempfile.TemporaryDirectory(prefix="rivet-package-foreign-") as tmp:
        project=Path(tmp)/"foreign"
        shutil.copytree(root/"examples"/"systems"/"foreign_project",project,ignore=shutil.ignore_patterns("build","rivet.lock"))
        lock_project(project)
        verify_project(project)
        project_exe=build_project(project,allow_c=True)
        foreign_project=output/("rivet-foreign-project"+extension)
        shutil.copy2(project_exe,foreign_project)
        project_result=subprocess.run([str(foreign_project)],capture_output=True,check=True,timeout=20)
        if project_result.stdout.splitlines()!=[b"2",b"42"]:
            raise RuntimeError("Packaged locked foreign project output mismatch")
    split_demo=subprocess.run([str(output/("rivet-split-views"+extension))],capture_output=True,check=True,timeout=20)
    if split_demo.stdout.splitlines()!=[b"42",b"2",b"2",b"12",b"30"]:
        raise RuntimeError("Packaged split views demo output mismatch")
    replace_demo=subprocess.run([str(output/("rivet-replace-owned"+extension))],capture_output=True,check=True,timeout=20)
    if replace_demo.stdout.splitlines()!=[b"before",b"after",b"42",b"before",b"replacement",b"1"]:
        raise RuntimeError("Packaged owned replacement demo output mismatch")
    atomic_demo=subprocess.run([str(output/("rivet-atomic-pair"+extension))],capture_output=True,check=True,timeout=20)
    if atomic_demo.stdout.splitlines()!=[b"1",b"0",b"20000",b"true",b"42"]:
        raise RuntimeError("Packaged atomic pair demo output mismatch")
    map_demo=subprocess.run([str(output/("rivet-parallel-map"+extension))],capture_output=True,check=True,timeout=20)
    if map_demo.stdout.splitlines()!=[b"12",b"121",b"4",b"16"]:
        raise RuntimeError("Packaged parallel map demo output mismatch")
    resolve_demo=subprocess.run([str(output/("rivet-resolve-host"+extension))],capture_output=True,check=True,timeout=20)
    if resolve_demo.stdout.splitlines()!=[b"true",b"true"]:
        raise RuntimeError("Packaged resolver demo output mismatch")
    ranges_demo=subprocess.run([str(output/("rivet-borrow-ranges"+extension))],capture_output=True,check=True,timeout=20)
    if ranges_demo.stdout.splitlines()!=[b"42",b"22",b"20",b"3"]:
        raise RuntimeError("Packaged disjoint range borrow demo output mismatch")
    partial_demo=subprocess.run([str(output/("rivet-partial-members"+extension))],capture_output=True,check=True,timeout=20)
    if partial_demo.stdout.splitlines()!=[b"payload",b"header",b"8",b"restored"]:
        raise RuntimeError("Packaged partial member fixture output mismatch")
    nested_demo=subprocess.run([str(output/("rivet-nested-partial"+extension))],capture_output=True,check=True,timeout=20)
    if nested_demo.stdout.splitlines()!=[b"body",b"meta",b"header",b"restored"]:
        raise RuntimeError("Packaged nested partial ownership fixture output mismatch")
    trait_project=root/"examples"/"systems"/"trait_project"/"main.rvt"
    trait_demo=build_native(trait_project.read_text(encoding="utf-8"),
        output/("rivet-module-traits"+extension),filename=str(trait_project),module_root=trait_project.parent)
    module_traits=subprocess.run([str(trait_demo)],capture_output=True,check=True,timeout=20)
    if module_traits.stdout.splitlines()!=[b"42",b"42",b"21"]:
        raise RuntimeError("Packaged linked trait fixture output mismatch")
    references=subprocess.run([str(output/("rivet-reference-returns"+extension))],capture_output=True,check=True,timeout=20)
    if references.stdout.splitlines()!=[b"42",b"42",b"9"]:
        raise RuntimeError("Packaged native reference return fixture output mismatch")
    disjoint=subprocess.run([str(output/("rivet-disjoint-borrows"+extension))],capture_output=True,check=True,timeout=20)
    if disjoint.stdout.splitlines()!=[b"34",b"43",b"56",b"31",b"25"]:
        raise RuntimeError("Packaged disjoint borrow fixture output mismatch")
    traits=subprocess.run([str(output/("rivet-static-traits"+extension))],capture_output=True,check=True,timeout=20)
    if traits.stdout.splitlines()!=[b"42",b"18"]:
        raise RuntimeError("Packaged static traits fixture output mismatch")
    bounds=subprocess.run([str(output/("rivet-generic-bounds"+extension))],capture_output=True,check=True,timeout=20)
    if bounds.stdout.splitlines()!=[b"42",b"5",b"true",b"7",b"9"]:
        raise RuntimeError("Packaged generic bounds fixture output mismatch")
    parallel=subprocess.run([str(output/("rivet-parallel"+extension))],capture_output=True,check=True,timeout=20)
    if parallel.stdout.splitlines()!=[b"55",b"210",b"1",b"0",b"-32768",b"4294967294",b"-3"]:
        raise RuntimeError("Packaged parallel fixture output mismatch")
    generic=subprocess.run([str(output/("rivet-data-generics"+extension))],capture_output=True,check=True,timeout=20)
    if generic.stdout.splitlines()!=[b"7",b"42",b"42",b"true",b"255"]:
        raise RuntimeError("Packaged generic data demo output mismatch")
    vectors=subprocess.run([str(output/("rivet-vectors"+extension))],capture_output=True,check=True,timeout=20)
    if vectors.stdout.splitlines()!=[b"100",b"42",b"43",b"4951",b"7",b"0",b"4"]:
        raise RuntimeError("Packaged vector demo output mismatch")
    bulk=subprocess.run([str(output/("rivet-bulk-vectors"+extension))],capture_output=True,check=True,timeout=20)
    if bulk.stdout.splitlines()!=[b"10",b"3",b"31",b"4",b"27",b"5",b"27"]:
        raise RuntimeError("Packaged bulk vector output mismatch")
    numerics=subprocess.run([str(output/("rivet-numerics"+extension))],capture_output=True,check=True,timeout=20)
    if numerics.stdout.splitlines()!=[b"3",b"4.5",b"20.25",b"-4",b"0.125",b"true"]:
        raise RuntimeError("Packaged native numerics demo output mismatch")
    returns=subprocess.run([str(output/("rivet-borrowed-returns"+extension))],capture_output=True,check=True,timeout=20)
    if returns.stdout.splitlines()!=[b"3",b"20",b"42",b"42",b"30"]:
        raise RuntimeError("Packaged borrowed returns demo output mismatch")
    mathdemo=subprocess.run([str(output/("rivet-math"+extension))],capture_output=True,check=True,timeout=20)
    if mathdemo.stdout.splitlines()!=[b"5",b"9",b"-3",b"-3",b"10",b"-8",b"10",b"0",b"true"]:
        raise RuntimeError("Packaged native math demo output mismatch")
    lifetimes=subprocess.run([str(output/("rivet-explicit-lifetimes"+extension))],capture_output=True,check=True,timeout=20)
    if lifetimes.stdout.splitlines()!=[b"20",b"42",b"42",b"2"]:
        raise RuntimeError("Packaged explicit lifetime fixture output mismatch")
    for name in ("recoverable-file","tcp-client","tcp-server","tcp-ipv6-server","stream-copy","udp-client"):
        usage=subprocess.run([str(output/("rivet-"+name+extension))],capture_output=True,timeout=20)
        if usage.returncode!=2 or not usage.stdout.startswith(b"Usage:"):
            raise RuntimeError("Packaged native utility usage check failed: "+name)
    library_source=(root/"examples"/"systems"/"checked_library.rvt").read_text(encoding="utf-8")
    exports=["square","divide","in_range","narrow"]
    library=build_library(library_source,output/("rivet-checked"+library_suffix()),exports)
    _,header=emit_library(library_source,exports)
    (output/"rivet-checked.h").write_text(header,encoding="utf-8")
    # Child process drops the Windows DLL handle before the artifact is archived.
    check="""import ctypes as c,sys
lib=c.CDLL(sys.argv[1]);f=lib.rivet_square
f.argtypes=[c.c_int64,c.POINTER(c.c_int64)];f.restype=c.c_int32
out=c.c_int64(0)
assert f(12,c.byref(out))==0 and out.value==144
assert f(-1,c.byref(out))==2 and out.value==144
assert f(8,c.byref(out))==0 and out.value==64
"""
    subprocess.run([sys.executable,"-c",check,str(library)],check=True,timeout=20)
    span_library_source=(root/"examples"/"systems"/"checked_spans.rvt").read_text(encoding="utf-8")
    span_exports=["total","scale"]
    span_library=build_library(span_library_source,output/("rivet-checked-spans"+library_suffix()),span_exports)
    _,span_header=emit_library(span_library_source,span_exports)
    (output/"rivet-checked-spans.h").write_text(span_header,encoding="utf-8")
    span_check="""import ctypes as c,sys
lib=c.CDLL(sys.argv[1]);I=c.c_int64;D=c.c_double
f=lib.rivet_total;f.argtypes=[c.POINTER(I),I,c.POINTER(I)];f.restype=c.c_int32
g=lib.rivet_scale;g.argtypes=[c.POINTER(D),I,D,c.POINTER(I)];g.restype=c.c_int32
out=I(0);a=(I*2)(20,22);b=(D*2)(1.5,3.5)
assert f(a,2,c.byref(out))==0 and out.value==42
assert f(a,2,c.cast(a,c.POINTER(I)))==1 and list(a)==[20,22]
assert g(b,2,2.0,c.byref(out))==0 and out.value==2 and list(b)==[3.0,7.0]
assert g(b,2,float("inf"),c.byref(out))==1 and list(b)==[3.0,7.0]
"""
    subprocess.run([sys.executable,"-c",span_check,str(span_library)],check=True,timeout=20)
    files=[{"name":path.name,"bytes":path.stat().st_size,"sha256":digest(path)} for path in sorted(output.iterdir()) if path.is_file()]
    manifest={"rivet":__version__,"system":platform.system(),"machine":platform.machine(),"python":platform.python_version(),
              "signed":False,"preview":True,"assets":files}
    (output/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
    (output/"SHA256SUMS").write_text("".join(f"{row['sha256']}  {row['name']}\n" for row in files),encoding="utf-8")
    print(json.dumps(manifest,indent=2))
if __name__=="__main__":
    main()
