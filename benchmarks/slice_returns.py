"""Measure returned zero-copy windows, direct views and owned copies."""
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


def run(passes=2000, runs=5, require_rust=False):
    if not 100 <= passes <= 10000 or not 1 <= runs <= 9:
        raise ValueError("pass or sample count outside bounds")
    cc=next((c for name in ("clang","gcc","cc") if (c:=shutil.which(name))),None)
    rust=shutil.which("rustc")
    if not cc or (require_rust and not rust):
        raise RuntimeError("Required installed compiler not found")
    common="""fn window(data:&Slice[u8], start:i64, stop:i64):&Slice[u8]
    return view(&data,start,stop)
end
fn window_from(data:&bytes, start:&i64, stop:i64):&Slice[u8] from data
    return view(&data,start,stop)
end
fn checksum(data:&Slice[u8]):i64
    let total=0
    for j in 0..len(data)
        total+=i64(data[j])
    end
    return total
end
let data=buffer(16384)
for i in 0..len(data)
    data[i]=u8(i%251)
end
let total=0
"""
    loop=f"for i in 0..{passes}\nlet start=(i*7)%15873\nlet stop=start+512\n"
    sources={
        "rivet_return":emit_c(common+loop+"let part=window(view(&data,0,16384),start,stop)\ntotal+=checksum(&part)\nend\nsay total\n"),
        "rivet_explicit":emit_c(common+loop+"let part=window_from(&data,&start,stop)\nstart=0\ntotal+=checksum(&part)\nend\nsay total\n"),
        "rivet_direct":emit_c(common+loop+"let part=view(&data,start,stop)\ntotal+=checksum(&part)\nend\nsay total\n"),
        "rivet_copy":emit_c(common+loop+"let owned=slice_bytes(&data,start,stop)\ntotal+=checksum(view(&owned,0,512))\nend\nsay total\n"),
        "c":f"""#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
int main(void){{
 uint8_t *data=malloc(16384); if(!data)return 1;
 for(int i=0;i<16384;i++)data[i]=i%251;
 int64_t total=0;
 for(int64_t i=0;i<{passes};i++){{
   int64_t start=(i*7)%15873, stop=start+512;
   if(start<0||stop<start||stop>16384)return 1;
   int64_t sum=0;
   for(int64_t j=start;j<stop;j++)if(__builtin_add_overflow(sum,(int64_t)data[j],&sum))return 1;
   if(__builtin_add_overflow(total,sum,&total))return 1;
 }}
 printf("%" PRId64 "\\n",total);free(data);return 0;
}}
"""
    }
    rs=f"""fn main(){{
 let mut data=Vec::<u8>::new(); data.try_reserve_exact(16384).unwrap();
 for i in 0..16384{{data.push((i%251) as u8);}}
 let mut total=0i64;
 for i in 0..{passes}{{
   let start=(i*7)%15873;let stop=start+512;
   let part=data.get(start..stop).unwrap();
   let sum=part.iter().try_fold(0i64,|s,x|s.checked_add(*x as i64)).unwrap();
   total=total.checked_add(sum).unwrap();
 }}
 println!("{{}}",total);
}}
"""
    prefix=[0]
    for i in range(16384):prefix.append(prefix[-1]+i%251)
    expected=sum(prefix[(i*7)%15873+512]-prefix[(i*7)%15873] for i in range(passes))
    with tempfile.TemporaryDirectory(prefix="rivet-return-bench-") as tmp:
        root=Path(tmp);suffix=".exe" if os.name=="nt" else "";commands={}
        for name,source in sources.items():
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
            start=perf_counter();p=subprocess.run([str(exe)],capture_output=True,check=True,timeout=30)
            elapsed=perf_counter()-start
            if p.stdout.strip()!=str(expected).encode() or p.stderr:
                raise RuntimeError("Incorrect slice checksum: "+str(exe))
            return elapsed
        for exe in binaries.values():sample(exe)
        names=list(binaries);times={name:[] for name in names}
        for i in range(runs):
            for name in names[i%len(names):]+names[:i%len(names)]:
                times[name].append(sample(binaries[name]))
        medians={k:median(v) for k,v in times.items()}
        return {"passes":passes,"window_bytes":512,"runs":runs,"checksum":expected,
                "compiler":subprocess.check_output([cc,"--version"],text=True).splitlines()[0],
                "rust_compiler":subprocess.check_output([rust,"--version"],text=True).strip() if rust else None,
                "median_process_seconds":medians,
                "note":"One checked sliding-window checksum. Explicit return-source and direct/returned views allocate no per-window copy; owned copies do. Includes startup and buffer construction, not a general language ranking."}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--passes",type=int,default=2000)
    p.add_argument("--runs",type=int,default=5)
    p.add_argument("--require-rust",action="store_true")
    a=p.parse_args()
    print(json.dumps(run(a.passes,a.runs,a.require_rust),indent=2))


if __name__=="__main__":
    main()
