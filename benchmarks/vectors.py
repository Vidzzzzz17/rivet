"""Native vector growth/pop benchmark; verifies results before timing.

The matched workload grows an i64 vector without pre-reservation, then pops
and adds each value. All implementations check allocation and arithmetic.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from statistics import median
from time import perf_counter

from rivet.native import emit_c

def run(elements=250_000,runs=5,require_rust=False):
    if not 1000<=elements<=1_000_000 or not 1<=runs<=9:
        raise ValueError("elements or run count outside bounds")
    cc=next((c for name in ("clang","gcc","cc") if (c:=shutil.which(name))),None)
    rust=shutil.which("rustc")
    if not cc or (require_rust and not rust):
        raise RuntimeError("Required installed compiler not found")
    expected=elements*(elements-1)//2
    rivet=f"""let items:Vec[i64]=vec()
for i in 0..{elements}
push(&mut items,i)
end
let total=0
while len(items)>0
total+=pop(&mut items)
end
say total
"""
    c=f"""#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
int main(void){{
 int64_t *v=NULL;size_t len=0,cap=0;
 for(int64_t i=0;i<{elements};i++){{
  if(len==cap){{ size_t next=cap?cap*2:4;
    if(next>16777216/sizeof(int64_t)){{free(v);return 1;}}
    int64_t *p=realloc(v,next*sizeof(int64_t));
    if(!p){{free(v);return 1;}} v=p;cap=next;
  }} v[len++]=i;
 }}
 int64_t sum=0; while(len){{
  int64_t item=v[--len];if(__builtin_add_overflow(sum,item,&sum)){{free(v);return 1;}}
 }} free(v);printf("%" PRId64 "\\n",sum);return 0;
}}
"""
    rs=f"""fn main(){{
 let mut v:Vec<i64>=Vec::new();
 for i in 0i64..{elements} {{
   assert!(v.len()<16777216/8); if v.len()==v.capacity(){{v.try_reserve(1).unwrap();}}
   v.push(i);
 }}
 let mut total:i64=0;while let Some(item)=v.pop(){{total=total.checked_add(item).unwrap();}}
 println!("{{}}",total);
}}
"""
    with tempfile.TemporaryDirectory(prefix="rivet-vector-bench-") as tmp:
        root=Path(tmp);suffix=".exe" if os.name=="nt" else ""
        (root/"rivet.c").write_text(emit_c(rivet),encoding="utf-8")
        (root/"checked.c").write_text(c,encoding="utf-8")
        (root/"checked.rs").write_text(rs,encoding="utf-8")
        commands={
            "rivet_o2":[cc,"-std=c11","-O2",str(root/"rivet.c")],
            "rivet_o3":[cc,"-std=c11","-O3",str(root/"rivet.c")],
            "c":[cc,"-std=c11","-O2",str(root/"checked.c")],
        }
        if rust:commands["rust"]=[rust,"-C","opt-level=2","-C","overflow-checks=yes",str(root/"checked.rs")]
        binaries={}
        for name,cmd in commands.items():
            exe=root/(name+suffix)
            subprocess.run([*cmd,"-o",str(exe)],check=True,timeout=120)
            binaries[name]=exe
        def sample(exe):
            started=perf_counter()
            result=subprocess.run([str(exe)],capture_output=True,check=True,timeout=30)
            elapsed=perf_counter()-started
            if result.stdout.strip()!=str(expected).encode("ascii") or result.stderr:
                raise RuntimeError("Wrong vector checksum from "+exe.name)
            return elapsed
        for exe in binaries.values():sample(exe)
        measurements={name:[] for name in binaries};names=list(binaries)
        for n in range(runs):
            for name in names[n%len(names):]+names[:n%len(names)]:
                measurements[name].append(sample(binaries[name]))
        return {"elements":elements,"runs_per_language":runs,"checksum":expected,
            "compiler":subprocess.run([cc,"--version"],capture_output=True,check=True,text=True,timeout=10).stdout.splitlines()[0],
            "rust_compiler":subprocess.run([rust,"--version"],capture_output=True,check=True,text=True,timeout=10).stdout.strip() if rust else None,
            "median_process_seconds":{name:median(xs) for name,xs in measurements.items()},
            "note":"One bounded allocation/growth and checked sum workload, process startup included; not a general ranking."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--elements",type=int,default=250_000)
    p.add_argument("--runs",type=int,default=5)
    p.add_argument("--require-rust",action="store_true")
    args=p.parse_args()
    print(json.dumps(run(args.elements,args.runs,args.require_rust),indent=2))

if __name__=="__main__":main()
