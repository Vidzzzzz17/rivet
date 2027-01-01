"""Measure zero-copy projected mutation versus remove/restore on one nested vector."""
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


def run(iterations=1_000_000,runs=5,require_rust=False):
    if not 1000<=iterations<=5_000_000 or not 1<=runs<=9:
        raise ValueError("iteration or run count outside bounds")
    cc=next((c for name in ("clang","gcc","cc") if (c:=shutil.which(name))),None)
    rust=shutil.which("rustc")
    if not cc or (require_rust and not rust):
        raise RuntimeError("Required installed compiler not found")
    start="""fn bump(x:&mut i64):i64
x+=1
return x
end
let outer:Vec[Vec[i64]]=vec()
let inner:Vec[i64]=vec()
for i in 0..64
push(&mut inner,0)
end
push(&mut outer,move(inner))
"""
    finish="""let result_value=pop(&mut outer)
say sum_range(&result_value,0,64)
"""
    direct=start+f"for i in 0..{iterations}\nbump(&mut outer[0][i%64])\nend\n"+finish
    restore=start+f"for i in 0..{iterations}\nlet child=pop(&mut outer)\nbump(&mut child[i%64])\npush(&mut outer,move(child))\nend\n"+finish
    c=f"""#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
typedef struct {{ int64_t *data; size_t len; }} Vec;
int main(void) {{
  Vec *outer=calloc(1,sizeof(Vec));
  if(!outer) return 1;
  outer[0].data=calloc(64,sizeof(int64_t)); outer[0].len=64;
  if(!outer[0].data) {{free(outer);return 1;}}
  for(int64_t i=0;i<{iterations};i++){{
    size_t j=(size_t)(i%64);
    if(j>=outer[0].len || __builtin_add_overflow(outer[0].data[j],(int64_t)1,&outer[0].data[j])) return 1;
  }}
  int64_t total=0;
  for(size_t j=0;j<outer[0].len;j++) if(__builtin_add_overflow(total,outer[0].data[j],&total)) return 1;
  printf("%" PRId64 "\\n",total); free(outer[0].data); free(outer); return 0;
}}
"""
    rs=f"""fn main(){{
 let mut child=Vec::<i64>::new(); child.try_reserve(64).unwrap(); child.resize(64,0);
 let mut outer=Vec::new(); outer.try_reserve(1).unwrap(); outer.push(child);
 for i in 0..{iterations} {{
  let v=outer.get_mut(0).unwrap().get_mut(i%64).unwrap();
  *v=v.checked_add(1).unwrap();
 }}
 let total=outer[0].iter().try_fold(0i64,|n,x|n.checked_add(*x)).unwrap();
 println!("{{}}",total);
}}
"""
    with tempfile.TemporaryDirectory(prefix="rivet-projection-bench-") as tmp:
        root=Path(tmp);suffix=".exe" if os.name=="nt" else ""
        sources={"rivet_projection":emit_c(direct),"rivet_remove_restore":emit_c(restore),"c":c}
        commands={}
        for name, source in sources.items():
            path=root/(name+".c");path.write_text(source,encoding="utf-8")
            commands[name]=[cc,"-std=c11","-O2",str(path)]
        if rust:
            path=root/"checked.rs";path.write_text(rs,encoding="utf-8")
            commands["rust"]=[rust,"-C","opt-level=2","-C","overflow-checks=yes",str(path)]
        binaries={}
        for name,cmd in commands.items():
            exe=root/(name+suffix);subprocess.run([*cmd,"-o",str(exe)],check=True,timeout=120)
            binaries[name]=exe
        def sample(exe):
            t=perf_counter();p=subprocess.run([str(exe)],capture_output=True,check=True,timeout=30)
            elapsed=perf_counter()-t
            if p.stdout.strip()!=str(iterations).encode() or p.stderr:
                raise RuntimeError("Incorrect projection checksum: "+str(exe))
            return elapsed
        for exe in binaries.values():sample(exe)
        names=list(binaries);times={name:[] for name in names}
        for i in range(runs):
            for name in names[i%len(names):]+names[:i%len(names)]:
                times[name].append(sample(binaries[name]))
        medians={k:median(v) for k,v in times.items()}
        return {"iterations":iterations,"runs":runs,"checksum":iterations,
                "compiler":subprocess.check_output([cc,"--version"],text=True).splitlines()[0],
                "rust_compiler":subprocess.check_output([rust,"--version"],text=True).strip() if rust else None,
                "median_process_seconds":medians,
                "projection_vs_remove_restore_speedup":medians["rivet_remove_restore"]/medians["rivet_projection"],
                "note":"One checked nested vector mutation workload. Includes startup and allocation. C and Rust allocate initial storage directly; not a general ranking."}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--iterations",type=int,default=1_000_000)
    p.add_argument("--runs",type=int,default=5)
    p.add_argument("--require-rust",action="store_true")
    a=p.parse_args()
    print(json.dumps(run(a.iterations,a.runs,a.require_rust),indent=2))


if __name__=="__main__":main()
