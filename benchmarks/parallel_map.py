"""Compare one versus four joined workers on the same checked i64 workload.

Includes allocation, initialization, process startup and full output checksum.
Requires POSIX C11/pthreads; optional Rust. Not a general language ranking.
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


def run(elements=100_000, rounds=128, runs=5, require_rust=False):
    if os.name=="nt":
        raise RuntimeError("Benchmark C baseline requires POSIX pthreads; native feature supports Windows")
    if not 1000<=elements<=500_000 or not 1<=rounds<=256 or not 1<=runs<=9:
        raise ValueError("Benchmark bound exceeded")
    cc=next((c for name in ("clang","gcc","cc") if (c:=shutil.which(name))),None)
    rust=shutil.which("rustc")
    if not cc or (require_rust and not rust):
        raise RuntimeError("Required installed compiler not found")
    def oracle(x):
        for _ in range(rounds):
            x=(x*17+23)%65521
        return x
    expected=sum(oracle(i%65521) for i in range(elements))
    rv=f"""fn work(input:i64):i64
let x=input
for j in 0..{rounds}
x=(x*17+23)%65521
end
return x
end
let input:Vec[i64]=vec()
reserve(&mut input,{elements})
for i in 0..{elements}
let n=push(&mut input,i%65521)
end
"""
    c=r'''#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <pthread.h>
typedef struct { const int64_t *src; int64_t *dst; size_t start,end; } Task;
static void *work(void *ptr) {
  Task *t=ptr;
  for(size_t i=t->start;i<t->end;i++){
    int64_t x=t->src[i];
    for(int r=0;r<ROUNDS;r++){
      if(__builtin_mul_overflow(x,(int64_t)17,&x) ||
         __builtin_add_overflow(x,(int64_t)23,&x)) abort();
      x%=65521;
    }
    t->dst[i]=x;
  }
  return NULL;
}
int main(void) {
  int64_t *src=malloc(ELEMENTS*sizeof(int64_t)),*dst=malloc(ELEMENTS*sizeof(int64_t));
  if(!src||!dst) return 1;
  for(size_t i=0;i<ELEMENTS;i++)src[i]=i%65521;
  Task tasks[LANES]; pthread_t threads[LANES];
  size_t start=0;
  for(size_t i=0;i<LANES;i++){
    size_t end=start+ELEMENTS/LANES+(i<ELEMENTS%LANES);
    tasks[i]=(Task){src,dst,start,end};start=end;
    if(i&&pthread_create(&threads[i],NULL,work,&tasks[i]))abort();
  }
  work(&tasks[0]);
  for(size_t i=1;i<LANES;i++)if(pthread_join(threads[i],NULL))abort();
  int64_t sum=0;
  for(size_t i=0;i<ELEMENTS;i++)if(__builtin_add_overflow(sum,dst[i],&sum))abort();
  printf("%" PRId64 "\n",sum);free(src);free(dst);return 0;
}
'''
    rs=r'''fn work(src:&[i64],dst:&mut [i64]){
 for (input,output) in src.iter().zip(dst){
  let mut x=*input;
  for _ in 0..ROUNDS{x=x.checked_mul(17).unwrap().checked_add(23).unwrap()%65521;}
  *output=x;
 }
}
fn main(){
 let mut src=Vec::<i64>::new();src.try_reserve_exact(ELEMENTS).unwrap();
 src.extend((0..ELEMENTS).map(|i|(i%65521) as i64));
 let mut dst=Vec::<i64>::new();dst.try_reserve_exact(ELEMENTS).unwrap();dst.resize(ELEMENTS,0);
 std::thread::scope(|scope|{
  let mut rest=&mut dst[..];let mut start=0;
  for lane in 0..LANES{
   let n=ELEMENTS/LANES+usize::from(lane<ELEMENTS%LANES);
   let (out,tail)=rest.split_at_mut(n);rest=tail;
   let input=&src[start..start+n];start+=n;
   if lane==LANES-1{work(input,out);}else{scope.spawn(move||work(input,out));}
  }
 });
 let sum=dst.iter().try_fold(0i64,|s,x|s.checked_add(*x)).unwrap();
 println!("{}",sum);
}
'''
    with tempfile.TemporaryDirectory(prefix="rivet-map-bench-") as tmp:
        root=Path(tmp);binaries={}
        for lanes in (1,4):
            sources={"rivet":emit_c(rv+f"let mapped=parallel_map(&input,work,{lanes})\nsay sum_range(&mapped,0,{elements})\n"),
                     "c":c.replace("ELEMENTS",str(elements)).replace("ROUNDS",str(rounds)).replace("LANES",str(lanes))}
            if rust:
                sources["rust"]=rs.replace("ELEMENTS",str(elements)).replace("ROUNDS",str(rounds)).replace("LANES",str(lanes))
            for lang,source in sources.items():
                key=f"{lang}_{lanes}";exe=root/key
                path=root/(key+(".rs" if lang=="rust" else ".c"))
                path.write_text(source,encoding="utf-8")
                cmd=([rust,"-C","opt-level=3","-C","overflow-checks=yes",str(path)] if lang=="rust"
                     else [cc,"-std=c11","-O3",str(path),"-pthread"])
                subprocess.run([*cmd,"-o",str(exe)],check=True,timeout=120)
                binaries[key]=exe
        def sample(exe):
            start=perf_counter()
            result=subprocess.run([str(exe)],capture_output=True,check=True,timeout=30)
            elapsed=perf_counter()-start
            if result.stdout.strip()!=str(expected).encode() or result.stderr:
                raise RuntimeError("Map checksum mismatch: "+exe.name)
            return elapsed
        for exe in binaries.values():sample(exe)
        names=list(binaries);times={name:[] for name in names}
        for i in range(runs):
            for key in names[i%len(names):]+names[:i%len(names)]:
                times[key].append(sample(binaries[key]))
        medians={k:median(v) for k,v in times.items()}
        return {"elements":elements,"rounds":rounds,"runs":runs,"checksum":expected,
                "compiler":subprocess.check_output([cc,"--version"],text=True).splitlines()[0],
                "rust_compiler":subprocess.check_output([rust,"--version"],text=True).strip() if rust else None,
                "median_process_seconds":medians,
                "speedup":{"rivet":medians["rivet_1"]/medians["rivet_4"],
                           "c":medians["c_1"]/medians["c_4"],
                           **({"rust":medians["rust_1"]/medians["rust_4"]} if rust else {})},
                "note":"Equivalent checked recurrence and verified output sum; process/thread startup and allocation included. Compiler optimization and CPU scheduling may differ."}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--elements",type=int,default=100_000)
    p.add_argument("--rounds",type=int,default=128)
    p.add_argument("--runs",type=int,default=5)
    p.add_argument("--require-rust",action="store_true")
    a=p.parse_args()
    print(json.dumps(run(a.elements,a.rounds,a.runs,a.require_rust),indent=2))
