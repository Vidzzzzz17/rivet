"""Native multi-producer/multi-consumer groups with ordered results."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from rivet.errors import RivetError
from rivet.native import build_native, emit_c, emit_library

CC=next((x for x in ("clang","gcc","cc") if shutil.which(x)),None)

MASK_WORKER="""fn worker(c:&ChannelI64,role:i64):i64
    if role>=0
        for i in 0..8
            if channel_send(&c,role*8+i,5000)!=ChannelStatus.Ok
                return -1
            end
        end
        return 8
    end
    let mask=0
    let value=-1
    for i in 0..8
        if channel_receive(&c,5000,&mut value)!=ChannelStatus.Ok
            return -1
        end
        if value<0 or value>=32
            return -2
        end
        let bit=1
        for j in 0..value
            bit=bit*2
        end
        if idiv(mask,bit)%2!=0
            return -3
        end
        mask=mask+bit
    end
    return mask
end
"""
STRESS_SOURCE="""fn worker(c:&ChannelI64,role:i64):i64
    if role>=0
        for i in 0..2500
            if channel_send(&c,role*2500+i,5000)!=ChannelStatus.Ok
                return -1
            end
        end
        return 2500
    end
    let total=0
    let value=-1
    for i in 0..2500
        if channel_receive(&c,5000,&mut value)!=ChannelStatus.Ok
            return -1
        end
        total=total+value
    end
    return total
end
let c=channel_i64(8)
let args=[0,1,2,3,-1,-2,-3,-4]
let outputs=channel_group(&c,worker,view(&args,0,8))
for i in 0..4
    say outputs[i]
end
let total=0
for i in 4..8
    total=total+outputs[i]
end
say total
"""

class GroupChecks(unittest.TestCase):
    def test_types_and_worker_effects(self):
        base="let c=channel_i64(4)\nlet args=[0,1]\n"
        for source in (
            MASK_WORKER+base+"let p=channel_group(&mut c,worker,view(&args,0,2))\n",
            MASK_WORKER+base+"let p=channel_group(&c,worker,args)\n",
            MASK_WORKER+base+"let x=[u8(0),u8(1)]\nlet p=channel_group(&c,worker,view(&x,0,2))\n",
            MASK_WORKER+base+"let p=channel_group(&c,worker,view(&mut args,0,2))\n",
            MASK_WORKER+base+"channel_group(&c,worker,view(&args,0,2))\n",
            "fn wrong(n:i64):i64=n\n"+base+"let p=channel_group(&c,wrong,view(&args,0,2))\n",
            "fn bad(c:&ChannelI64,n:i64):i64\nsay n\nreturn n\nend\n"+base+"let p=channel_group(&c,bad,view(&args,0,2))\n",
            "fn helper(n:i64):i64\nsay n\nreturn n\nend\nfn bad(c:&ChannelI64,n:i64):i64=helper(n)\n"+base+"let p=channel_group(&c,bad,view(&args,0,2))\n",
            MASK_WORKER+"""fn bad(c:&ChannelI64,n:i64):i64
let args=[0,1]
let p=channel_group(&c,worker,view(&args,0,2))
return p[0]
end
"""+base+"let p=channel_group(&c,bad,view(&args,0,2))\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError): emit_c(source)
        with self.assertRaises(RivetError):
            emit_library(MASK_WORKER+"fn f(n:i64):i64\nlet c=channel_i64(1)\nlet a=[n]\nlet p=channel_group(&c,worker,view(&a,0,1))\nreturn p[0]\nend\n",["f"])

@unittest.skipUnless(CC,"native C compiler required")
class GroupExecution(unittest.TestCase):
    def execute(self,source):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);exe=root/("group.exe" if os.name=="nt" else "group")
            if sys.platform.startswith("linux"):
                c=root/"group.c";c.write_text(emit_c(source),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O2","-pthread","-DRIVET_TRACK_HEAP",
                                "-fsanitize=undefined","-fno-sanitize-recover=all",
                                str(c),"-o",str(exe)],check=True,timeout=60)
            else: build_native(source,exe,compiler=CC,opt_level="3")
            return subprocess.run([str(exe)],capture_output=True,timeout=30)

    def test_mpmc_exactly_once_across_capacity_and_result_order(self):
        source=MASK_WORKER+"""let args=[0,1,2,3,-1,-2,-3,-4]
for cap in 1..9
    let c=channel_i64(cap)
    let outputs=channel_group(&c,worker,view(&args,0,8))
    say len(outputs)
    for i in 0..4
        say outputs[i]
    end
    let total=0
    let bit=1
    for j in 0..32
        let present=0
        for i in 4..8
            if outputs[i]<0
                exit_status(4)
            end
            present=present+idiv(outputs[i],bit)%2
        end
        if present!=1
            exit_status(5)
        end
        total=total+bit
        bit=bit*2
    end
    say total
end
"""
        p=self.execute(source)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),b"8 8 8 8 8 4294967295".split()*8)

    def test_ten_thousand_values_under_contention(self):
        p=self.execute(STRESS_SOURCE)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),b"2500 2500 2500 2500 49995000".split())

    def test_single_worker_vector_order_and_empty_limit_traps(self):
        worker="""fn worker(c:&ChannelI64,x:i64):i64
return x
end
"""
        source=worker+"""let c=channel_i64(1)
let args:Vec[i64]=vec()
push(&mut args,42)
let p=channel_group(&c,worker,&args)
say len(p)
say p[0]
"""
        p=self.execute(source)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),b"1 42".split())
        for src in (
            worker+"let c=channel_i64(1)\nlet args:Vec[i64]=vec()\nlet p=channel_group(&c,worker,&args)\n",
            worker+"let c=channel_i64(1)\nlet a=[1,2,3,4,5,6,7,8,9]\nlet p=channel_group(&c,worker,view(&a,0,9))\n",
        ):
            with self.subTest(src=src):
                p=self.execute(src)
                self.assertNotEqual(p.returncode,0)
                self.assertIn(b"channel group size must be 1..8",p.stderr)
