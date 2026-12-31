"""Checked integer compute benchmark; compare identical Rivet/C/Rust algorithms.

No dependency downloads. Measures median fresh-process time, including startup,
and verifies every result against a Python arbitrary-precision oracle.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
import tempfile
from time import perf_counter

from rivet.native import emit_c

def run(iterations=5_000_000,runs=5,require_rust=False):
    if not 1000<=iterations<=10_000_000 or not 1<=runs<=9:
        raise ValueError("iterations or run count outside benchmark bounds")
    cc=next((c for name in ("clang","gcc","cc") if (c:=shutil.which(name))),None)
    rust=shutil.which("rustc")
    if not cc or (require_rust and not rust):
        raise RuntimeError("Required installed compiler not found")
    expected=1
    for index in range(iterations):
        expected=(expected*(index%97+1)+index)%1000003
    rv=f"""let total=1
for index in 0..{iterations}
    total=(total*(index%97+1)+index)%1000003
end
say total
"""
    c=f"""#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
int main(void){{
  int64_t total=1;
  for(int64_t i=0;i<{iterations};++i){{
    int64_t multiplied, added;
    if(__builtin_mul_overflow(total,i%97+1,&multiplied)||
       __builtin_add_overflow(multiplied,i,&added))return 1;
    total=added%1000003;
  }}
  printf("%" PRId64 "\\n",total);return 0;
}}
"""
    rs=f"""fn main(){{
 let mut total:i64=1;
 for i in 0i64..{iterations} {{
   total=total.checked_mul(i%97+1).unwrap().checked_add(i).unwrap()%1000003;
 }}
 println!("{{}}",total);
}}
"""
    with tempfile.TemporaryDirectory(prefix="rivet-compute-") as tmp:
        root=Path(tmp);suffix=".exe" if os.name=="nt" else ""
        sources={"rivet":root/"rivet.c","c":root/"checked.c","rust":root/"checked.rs"}
        sources["rivet"].write_text(emit_c(rv),encoding="utf-8")
        sources["c"].write_text(c,encoding="utf-8")
        sources["rust"].write_text(rs,encoding="utf-8")
        commands={
          "rivet_intrinsic":[cc,"-std=c11","-O2","-DRIVET_INTRINSIC_CHECKS",str(sources["rivet"])],
          "rivet_o3":[cc,"-std=c11","-O3","-DRIVET_PORTABLE_CHECKS",str(sources["rivet"])],
          "rivet_portable":[cc,"-std=c11","-O2","-DRIVET_PORTABLE_CHECKS",str(sources["rivet"])],
          "c":[cc,"-std=c11","-O2",str(sources["c"])],
        }
        if rust:
            commands["rust"]=[rust,"-C","opt-level=2","-C","overflow-checks=yes",str(sources["rust"])]
        executables={};compile_times={}
        for name,cmd in commands.items():
            executable=root/(name+suffix)
            start=perf_counter()
            subprocess.run([*cmd,"-o",str(executable)],check=True,timeout=120)
            compile_times[name]=perf_counter()-start;executables[name]=executable
        def sample(executable):
            start=perf_counter()
            p=subprocess.run([str(executable)],capture_output=True,check=True,timeout=120)
            elapsed=perf_counter()-start
            if p.stdout.strip()!=str(expected).encode("ascii") or p.stderr:
                raise RuntimeError(f"Incorrect checked result from {executable.name}")
            return elapsed
        for executable in executables.values():sample(executable)
        samples={name:[] for name in executables};names=list(executables)
        for n in range(runs):
            order=names[n%len(names):]+names[:n%len(names)]
            for name in order:samples[name].append(sample(executables[name]))
        medians={name:median(values) for name,values in samples.items()}
        return {"iterations":iterations,"runs_per_language":runs,"checksum":expected,
                "compiler":subprocess.run([cc,"--version"],capture_output=True,text=True,check=True,timeout=10).stdout.splitlines()[0],
                "rust_compiler":subprocess.run([rust,"--version"],capture_output=True,text=True,check=True,timeout=10).stdout.strip() if rust else None,
                "build_seconds":compile_times,"median_process_seconds":medians,
                "intrinsic_vs_portable_speedup":medians["rivet_portable"]/medians["rivet_intrinsic"],
                "o3_vs_o2_speedup":medians["rivet_portable"]/medians["rivet_o3"],
                "note":"One checked integer recurrence, including process startup; not a general language ranking."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--iterations",type=int,default=5_000_000)
    p.add_argument("--runs",type=int,default=5)
    p.add_argument("--require-rust",action="store_true")
    args=p.parse_args()
    print(json.dumps(run(args.iterations,args.runs,args.require_rust),indent=2))

if __name__=="__main__":main()
