"""Bounded FIFO channels: ownership, real contention, expiry and close."""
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
BASE="let c=channel_i64(2)\nlet out=91\n"
PRODUCER="""fn producer(c:&ChannelI64,n:i64):i64
    for i in 0..n
        if channel_send(&c,i,5000)!=ChannelStatus.Ok
            return -1
        end
    end
    channel_close(&c)
    return n
end
"""
CONSUMER="""fn consumer(c:&ChannelI64,n:i64):i64
    let value=-1
    let total=0
    for i in 0..n
        if channel_receive(&c,5000,&mut value)!=ChannelStatus.Ok
            return -1
        end
        if value!=i
            return -2
        end
        total=total+value
    end
    if channel_receive(&c,5000,&mut value)!=ChannelStatus.Closed
        return -3
    end
    return total
end
"""

class ChannelChecks(unittest.TestCase):
    def test_types_ownership_effects(self):
        for source in (
            BASE+"say channel_send(&mut c,1,0)==ChannelStatus.Ok\n",
            BASE+"say channel_receive(&c,1,&out)==ChannelStatus.Ok\n",
            BASE+"say channel_send(&c,u8(1),0)==ChannelStatus.Ok\n",
            BASE+"let b=move(c)\nsay channel_close(&c)\n",
            "let v:Vec[ChannelI64]=vec()\n",
            "struct Foo\nfield c:ChannelI64\nend\n",
            "enum E\ncase Item(ChannelI64)\nend\n",
            "fn f(c:&ChannelI64):i64\nrequires channel_close(&c)\nreturn 1\nend\n",
            "fn f(n:i64):i64\nlet c=channel_i64(1)\nreturn 1\nend\nlet p=parallel_pair(f,1,f,2)\n",
            """fn bad(c:&ChannelI64,n:i64):i64
say n
return n
end
let c=channel_i64(1)
let p=channel_pair(&c,bad,1,bad,2)
""",
            """fn bad(c:&ChannelI64,n:i64):i64
let p=bytes_from("file")
return n
end
let c=channel_i64(1)
let p=channel_pair(&c,bad,1,bad,2)
""",
            """fn handler(req:&bytes,res:&mut bytes):bool
let c=channel_i64(1)
return true
end
let host=bytes_from("127.0.0.1")
say tcp_serve(&host,1234,handler,1,4,4,100)==ServerStatus.Ok
""",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError): emit_c(source)
        with self.assertRaises(RivetError):
            emit_library("fn f(n:i64):i64\nlet c=channel_i64(1)\nreturn n\nend\n",["f"])
        emit_c("fn identity[T](x:T):T=x\nlet s=identity[ChannelStatus](ChannelStatus.Ok)\nsay s==ChannelStatus.Ok\n")

@unittest.skipUnless(CC,"native C compiler required")
class ChannelExecution(unittest.TestCase):
    def execute(self,source):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);exe=root/("channel.exe" if os.name=="nt" else "channel")
            if sys.platform.startswith("linux"):
                c=root/"channel.c";c.write_text(emit_c(source),encoding="utf-8")
                subprocess.run([CC,"-std=c11","-O2","-pthread","-DRIVET_TRACK_HEAP",
                                "-fsanitize=undefined","-fno-sanitize-recover=all",
                                str(c),"-o",str(exe)],check=True,timeout=60)
            else: build_native(source,exe,compiler=CC,opt_level="3")
            return subprocess.run([str(exe)],capture_output=True,timeout=30)

    def test_real_joined_fifo_contention_and_wraparound(self):
        source=PRODUCER+CONSUMER+"""for size in 1..9
    let c=channel_i64(size)
    let p=channel_pair(&c,producer,5000,consumer,5000)
    say p[0]
    say p[1]
end
"""
        p=self.execute(source)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),b"5000 12497500".split()*8)

    def test_nonblocking_and_wait_close_drain(self):
        source=BASE+"""say channel_receive(&c,0,&mut out)==ChannelStatus.Timeout
say out
say channel_receive(&c,10,&mut out)==ChannelStatus.Timeout
say out
say channel_send(&c,11,0)==ChannelStatus.Ok
say channel_send(&c,-9223372036854775808,0)==ChannelStatus.Ok
say channel_send(&c,99,0)==ChannelStatus.Timeout
say channel_close(&c)
say channel_close(&c)
say channel_send(&c,5,0)==ChannelStatus.Closed
say channel_receive(&c,0,&mut out)==ChannelStatus.Ok
say out
say channel_receive(&c,0,&mut out)==ChannelStatus.Ok
say out
say channel_receive(&c,10,&mut out)==ChannelStatus.Closed
say out
"""
        p=self.execute(source)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),
            b"true 91 true 91 true true true true false true true 11 true -9223372036854775808 true -9223372036854775808".split())

    def test_close_wakes_waiters_and_output_preserved(self):
        source="""fn sender(c:&ChannelI64,x:i64):i64
    if channel_send(&c,x,5000)==ChannelStatus.Closed
        return 11
    end
    return -1
end
fn receiver(c:&ChannelI64,x:i64):i64
    let value=x
    if channel_receive(&c,5000,&mut value)==ChannelStatus.Closed
        return value
    end
    return -1
end
fn closer(c:&ChannelI64,x:i64):i64
    channel_close(&c)
    return x
end
let full=channel_i64(1)
channel_send(&full,4,0)
let a=channel_pair(&full,sender,9,closer,22)
say a[0]
say a[1]
let empty=channel_i64(1)
let b=channel_pair(&empty,receiver,33,closer,44)
say b[0]
say b[1]
let moved=move(empty)
let value=91
say channel_receive(&moved,0,&mut value)==ChannelStatus.Closed
say value
"""
        p=self.execute(source)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),b"11 22 33 44 true 91".split())

    def test_invalid_capacity_and_timeout(self):
        for source,error in (
            ("let c=channel_i64(0)\n","capacity must be"),
            ("let c=channel_i64(1025)\n","capacity must be"),
            (BASE+"say channel_send(&c,1,-1)==ChannelStatus.Ok\n","timeout must be"),
            (BASE+"say channel_receive(&c,60001,&mut out)==ChannelStatus.Ok\n","timeout must be"),
        ):
            with self.subTest(source=source):
                p=self.execute(source)
                self.assertNotEqual(p.returncode,0)
                self.assertIn(error.encode(),p.stderr)
