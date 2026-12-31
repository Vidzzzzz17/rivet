"""Reproducible bounded native checksum benchmark: Rivet, C, optional Rust.

Measures fresh process wall time including loading one identical binary file.
No downloads, no unstated claims about language-wide performance.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
from statistics import median
import subprocess
import tempfile
from time import perf_counter

from rivet.native import build_native

RIVET = """let path=arg_bytes(0)
let data=read_file(&path,16777216)
let total=0
for i in 0..len(data)
    total += i64(data[i])*(i%257+1)
end
say total
"""
C = r'''#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    FILE *f = fopen(argv[1], "rb");
    if (!f) return 3;
    uint8_t *b = malloc(16777216);
    if (!b) { fclose(f); return 4; }
    size_t n = fread(b, 1, 16777216, f);
    int extra = n == 16777216 ? fgetc(f) : EOF;
    int err = ferror(f);
    int closed = fclose(f);
    if (extra != EOF || err || closed == EOF) { free(b); return 5; }
    int64_t total = 0;
    for (size_t i = 0; i < n; ++i) {
        int64_t term = (int64_t)b[i] * (int64_t)(i % 257 + 1);
        if (total > INT64_MAX - term) { free(b); return 6; }
        total += term;
    }
    free(b);
    printf("%" PRId64 "\n", total);
    return 0;
}
'''
RUST = r'''use std::fs::File;
use std::io::{Read, Error, ErrorKind};
fn main() -> std::io::Result<()> {
    let mut args = std::env::args_os().skip(1);
    let name = args.next().ok_or_else(||Error::new(ErrorKind::InvalidInput,"path"))?;
    if args.next().is_some() {return Err(Error::new(ErrorKind::InvalidInput,"args"));}
    let mut input = File::open(name)?.take(16_777_217);
    let mut data = Vec::new();
    input.read_to_end(&mut data)?;
    if data.len() > 16_777_216 {return Err(Error::new(ErrorKind::InvalidData,"limit"));}
    let mut total: i64 = 0;
    for (i, b) in data.iter().enumerate() {
        let term = (*b as i64).checked_mul((i % 257 + 1) as i64).unwrap();
        total = total.checked_add(term).unwrap();
    }
    println!("{}", total);
    Ok(())
}
'''
def run(size, runs, require_rust=False):
    if not 1 <= size <= 16_777_216 or not 1 <= runs <= 9:
        raise ValueError("size or run count outside bounds")
    cc=next((p for name in ("clang","gcc","cc") if (p:=shutil.which(name))),None)
    rust=shutil.which("rustc")
    if not cc or (require_rust and not rust):
        raise RuntimeError("Required local compiler not installed")
    import os
    suffix=".exe" if os.name=="nt" else ""
    with tempfile.TemporaryDirectory(prefix="rivet-compare-") as tmp:
        root=Path(tmp)
        data=(bytes(range(256))*((size+255)//256))[:size]
        expected=sum(b*(i%257+1) for i,b in enumerate(data))
        path=root/"input.bin";path.write_bytes(data)
        executables={}
        compile_times={}
        def compile_one(name,action):
            out=root/(name+suffix)
            start=perf_counter();action(out)
            compile_times[name]=perf_counter()-start
            executables[name]=out
        compile_one("rivet",lambda out:build_native(RIVET,out,compiler=cc))
        c=root/"checksum.c";c.write_text(C,encoding="utf-8")
        compile_one("c",lambda out:subprocess.run([cc,"-std=c11","-O2",str(c),"-o",str(out)],check=True,timeout=120))
        if rust:
            rs=root/"checksum.rs";rs.write_text(RUST,encoding="utf-8")
            compile_one("rust",lambda out:subprocess.run([rust,"-C","opt-level=2","-C","overflow-checks=yes",str(rs),"-o",str(out)],check=True,timeout=120))
        samples={name:[] for name in executables}
        for _ in range(runs):
            for name,exe in executables.items():
                start=perf_counter()
                p=subprocess.run([str(exe),str(path)],capture_output=True,check=True,timeout=120)
                elapsed=perf_counter()-start
                if p.stdout.strip()!=str(expected).encode("ascii") or p.stderr:
                    raise RuntimeError(f"{name} checksum mismatch")
                samples[name].append(elapsed)
        return {"bytes":size,"runs_per_language":runs,"checksum":expected,
                "c_compiler":subprocess.run([cc,"--version"],capture_output=True,text=True,check=True,timeout=10).stdout.splitlines()[0],
                "rust_compiler":subprocess.run([rust,"--version"],capture_output=True,text=True,check=True,timeout=10).stdout.strip() if rust else None,
                "build_seconds":compile_times,"median_process_seconds":{name:median(vals) for name,vals in samples.items()},
                "note":"One bounded file-read/checksum workload; includes process and I/O time. Rust unavailable if rust_compiler is null."}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size",type=int,default=1_048_576)
    parser.add_argument("--runs",type=int,default=5)
    parser.add_argument("--require-rust",action="store_true")
    args=parser.parse_args()
    print(json.dumps(run(args.size,args.runs,args.require_rust),indent=2))

if __name__=="__main__":
    main()
