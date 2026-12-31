"""Compare checked scalar and range-reduction native code; exact oracle first."""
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

def run(elements=500_000,passes=64,runs=5,require_rust=False):
    if not 1000<=elements<=1_000_000 or not 1<=passes<=128 or passes>=elements or not 1<=runs<=9:
        raise ValueError("workload outside benchmark limits")
    cc=next((p for n in ("clang","gcc","cc") if (p:=shutil.which(n))),None)
    rust=shutil.which("rustc")
    if not cc or (require_rust and not rust):
        raise RuntimeError("Required compiler absent")
    data=[i%1009 for i in range(elements)]
    expected=sum(data)*passes-sum(sum(data[:i]) for i in range(passes))
    head=f"""let values:Vec[u32]=vec()
reserve(&mut values,{elements})
for i in 0..{elements}
push(&mut values,u32(i%1009))
end
let total=0
for lane in 0..{passes}
"""
    baseline=head+f"""let partial=0
for j in lane..{elements}
partial+=i64(values[j])
end
total+=partial
end
say total
"""
    bulk=head+f"""total+=sum_range(&values,lane,{elements})
end
say total
"""
    # Identical bounded values and partial sums fit i64 by construction.
    c=f"""#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
int main(void){{
 uint32_t *a=malloc(sizeof(uint32_t)*{elements}); if(!a)return 1;
 for(int64_t i=0;i<{elements};++i)a[i]=(uint32_t)(i%1009);
 int64_t total=0;for(int64_t lane=0;lane<{passes};lane++){{
  int64_t p=0;for(int64_t j=lane;j<{elements};j++)p+=(int64_t)a[j];
  if(__builtin_add_overflow(total,p,&total)){{free(a);return 1;}}
 }}
 free(a);printf("%" PRId64 "\\n",total);return 0;
}}
"""
    rs=f"""fn main(){{
 let a:Vec<u32>=(0..{elements}u32).map(|i|i%1009).collect();
 let mut total=0i64;for lane in 0..{passes} {{
   let partial:i64=a[lane..].iter().map(|v|i64::from(*v)).sum();
   total=total.checked_add(partial).unwrap();
 }}
 println!("{{}}",total);
}}
"""
    with tempfile.TemporaryDirectory(prefix="rivet-bulk-") as tmp:
        root=Path(tmp);suffix=".exe" if os.name=="nt" else ""
        sources={"rivet_scalar":emit_c(baseline),"rivet_bulk":emit_c(bulk),"c":c,"rust":rs}
        bins={}
        for name,source in sources.items():
            if name=="rust" and not rust:continue
            src=root/(name+(".rs" if name=="rust" else ".c"))
            src.write_text(source,encoding="utf-8")
            exe=root/(name+suffix)
            cmd=[rust,"-C","opt-level=2","-C","overflow-checks=no",str(src)] if name=="rust" else [cc,"-std=c11","-O2",str(src)]
            # Rust unchecked sum here is safe by this bounded positive oracle;
            # the outer sum remains explicitly checked. Rivet bulk has a
            # stronger universal narrow-type bound, not a benchmark exception.
            subprocess.run([*cmd,"-o",str(exe)],check=True,timeout=120)
            bins[name]=exe
        def sample(exe):
            start=perf_counter()
            p=subprocess.run([str(exe)],capture_output=True,check=True,timeout=60)
            elapsed=perf_counter()-start
            if p.stdout.strip()!=str(expected).encode() or p.stderr:raise RuntimeError("Incorrect output from "+exe.name)
            return elapsed
        for exe in bins.values():sample(exe)
        measures={key:[] for key in bins};names=list(bins)
        for i in range(runs):
            for key in names[i%len(names):]+names[:i%len(names)]:measures[key].append(sample(bins[key]))
        medians={key:median(values) for key,values in measures.items()}
        return {"elements":elements,"passes":passes,"runs_per_language":runs,"checksum":expected,
            "compiler":subprocess.run([cc,"--version"],capture_output=True,text=True,check=True,timeout=10).stdout.splitlines()[0],
            "rust_compiler":subprocess.run([rust,"--version"],capture_output=True,text=True,check=True,timeout=10).stdout.strip() if rust else None,
            "median_process_seconds":medians,"bulk_vs_scalar_speedup":medians["rivet_scalar"]/medians["rivet_bulk"],
            "note":"Bounded narrow-element reduction; C/Rust partial sums proven by workload limit, outer sums checked. Includes initialization and process startup; not a general ranking."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--elements",type=int,default=500_000)
    p.add_argument("--passes",type=int,default=64)
    p.add_argument("--runs",type=int,default=5)
    p.add_argument("--require-rust",action="store_true")
    a=p.parse_args()
    print(json.dumps(run(a.elements,a.passes,a.runs,a.require_rust),indent=2))
if __name__=="__main__":main()
