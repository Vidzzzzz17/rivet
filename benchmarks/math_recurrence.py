"""Compare equivalent checked square-root recurrences, including process startup."""
from __future__ import annotations
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from statistics import median
from time import perf_counter

from rivet.native import emit_c


def run(iterations=5_000_000, runs=5, require_rust=False):
    if not 1000 <= iterations <= 10_000_000 or not 1 <= runs <= 9:
        raise ValueError("iteration or sample count outside bounds")
    cc = next((c for name in ("clang","gcc","cc") if (c := shutil.which(name))), None)
    rust = shutil.which("rustc")
    if not cc or (require_rust and not rust):
        raise RuntimeError("Required installed compiler not found")
    source = f"""let value = 1.0
for i in 0..{iterations}
    value = f64_sqrt(value + 0.001)
end
say value
"""
    c = f"""#include <stdint.h>
#include <stdio.h>
#include <math.h>
int main(void) {{
 double value=1.0;
 for(int64_t i=0;i<{iterations};i++){{
   double argument=value+0.001;
   if(!isfinite(argument)||argument<0.0)return 1;
   value=sqrt(argument);
   if(!isfinite(value))return 1;
 }}
 printf("%.17g\\n",value); return 0;
}}
"""
    rs = f"""fn main(){{
 let mut value=1.0f64;
 for _ in 0..{iterations} {{
   let argument=value+0.001;
   assert!(argument.is_finite() && argument>=0.0);
   value=argument.sqrt();
   assert!(value.is_finite());
 }}
 println!("{{:.17e}}",value);
}}
"""
    expected=1.0
    for _ in range(iterations):
        expected=math.sqrt(expected+0.001)
    with tempfile.TemporaryDirectory(prefix="rivet-math-bench-") as tmp:
        root=Path(tmp);suffix=".exe" if os.name=="nt" else ""
        commands={}
        rivet_path=root/"rivet.c";rivet_path.write_text(emit_c(source),encoding="utf-8")
        c_path=root/"checked.c";c_path.write_text(c,encoding="utf-8")
        for name,path,level in (("rivet_o2",rivet_path,"2"),("rivet_o3",rivet_path,"3"),("c",c_path,"2")):
            commands[name]=[cc,"-std=c11","-O"+level,"-ffp-contract=off",str(path)]+(["-lm"] if os.name!="nt" else [])
        if rust:
            path=root/"checked.rs";path.write_text(rs,encoding="utf-8")
            commands["rust"]=[rust,"-C","opt-level=2",str(path)]
        binaries={}
        for name,cmd in commands.items():
            exe=root/(name+suffix)
            subprocess.run([*cmd,"-o",str(exe)],check=True,timeout=120)
            binaries[name]=exe
        def sample(exe):
            start=perf_counter()
            p=subprocess.run([str(exe)],capture_output=True,check=True,timeout=30)
            elapsed=perf_counter()-start
            if float(p.stdout.strip())!=expected or p.stderr:
                raise RuntimeError("Incorrect floating-point checksum: "+str(exe))
            return elapsed
        for exe in binaries.values(): sample(exe)
        names=list(binaries);times={name:[] for name in names}
        for i in range(runs):
            for name in names[i%len(names):]+names[:i%len(names)]:
                times[name].append(sample(binaries[name]))
        return {"iterations":iterations,"runs":runs,"checksum":expected.hex(),
                "compiler":subprocess.check_output([cc,"--version"],text=True).splitlines()[0],
                "rust_compiler":subprocess.check_output([rust,"--version"],text=True).strip() if rust else None,
                "median_process_seconds":{k:median(v) for k,v in times.items()},
                "note":"One square-root recurrence, checked domain and finite results, exact binary64 result compared with Python. Includes startup; no general speed claim."}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--iterations",type=int,default=5_000_000)
    p.add_argument("--runs",type=int,default=5)
    p.add_argument("--require-rust",action="store_true")
    a=p.parse_args()
    print(json.dumps(run(a.iterations,a.runs,a.require_rust),indent=2))


if __name__=="__main__":
    main()
