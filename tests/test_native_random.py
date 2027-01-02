"""Bounded OS randomness with real native output and injected source failure."""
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
BASE='let out=bytes_from("prior")\n'
MARKER="#define RIVET_RANDOM 1\n"

class RandomChecks(unittest.TestCase):
    def test_explicit_output_borrow_and_count(self):
        for source in (
            BASE+"say random_bytes(&out,32)==RandomStatus.Ok\n",
            BASE+"say random_bytes(&mut out,true)==RandomStatus.Ok\n",
            BASE+"say random_bytes(&mut out)==RandomStatus.Ok\n",
            BASE+"let view1=view(&out,0,1)\nsay random_bytes(&mut out,32)==RandomStatus.Ok\n",
            BASE+"say random_bytes(&mut out,len(out))==RandomStatus.Ok\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)

    def test_effect_restrictions(self):
        for source in (
            'fn f(out:&mut bytes):i64\nrequires random_bytes(&mut out,1)==RandomStatus.Ok\nreturn 1\nend\n',
            'fn f(n:i64):i64\n'+BASE+'random_bytes(&mut out,32)\nreturn n\nend\nlet r=parallel_pair(f,1,f,2)\n',
            'fn f(req:&bytes,res:&mut bytes):bool\nreturn random_bytes(&mut res,32)==RandomStatus.Ok\nend\nlet host=bytes_from("127.0.0.1")\nlet r=tcp_serve(&host,1234,f,1,64,64,10)\n',
        ):
            with self.subTest(source=source), self.assertRaises(RivetError):
                emit_c(source)
        with self.assertRaises(RivetError):
            emit_library('fn f(n:i64):i64\n'+BASE+'random_bytes(&mut out,32)\nreturn n\nend\n',["f"])

    def test_status_without_runtime_and_enabled_feature(self):
        status="fn identity[T](s:T):T=s\nlet status=identity[RandomStatus](RandomStatus.Ok)\nmatch status\n"
        status+="".join("case RandomStatus."+v+"\nsay 1\n" for v in ("Ok","InvalidLimit","SourceError"))+"end\n"
        self.assertNotIn(MARKER,emit_c(status))
        generated=emit_c(BASE+"say random_bytes(&mut out,1)==RandomStatus.Ok\n")
        self.assertIn(MARKER,generated)
        # Apple SDK declares getentropy in sys/random.h, just like glibc.
        self.assertIn("#elif defined(__linux__) || defined(__APPLE__)\n#include <sys/random.h>",generated)
        self.assertNotIn(MARKER,emit_c("say 42\n"))

@unittest.skipUnless(CC,"native C compiler required")
class RandomExecution(unittest.TestCase):
    def execute(self,source,*,tracked=False,wrapper=None):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            exe=root/("random.exe" if os.name=="nt" else "random")
            if tracked or wrapper is not None:
                c=root/"random.c"
                c.write_text(emit_c(source),encoding="utf-8")
                flags=["-DRIVET_TRACK_HEAP","-fsanitize=undefined","-fno-sanitize-recover=all"]
                extra=[]
                if wrapper is not None:
                    fixture=root/"fault.c"
                    fixture.write_text(wrapper,encoding="utf-8")
                    extra=[str(fixture),"-Wl,--wrap=getentropy"]
                subprocess.run([CC,"-std=c11","-O2",*flags,str(c),*extra,"-o",str(exe)],
                               check=True,timeout=60)
            else:
                build_native(source,exe,compiler=CC)
            result=subprocess.run([str(exe)],capture_output=True,timeout=15,check=True)
            self.assertEqual(result.stderr,b"")
            return result.stdout

    def test_actual_bytes_from_os(self):
        # Raw stdout, two independent process executions. A diversity smoke
        # check detects trivial zero/fixed output; not a statistical or
        # cryptographic validation of the operating system's provider.
        source='''let out=buffer(0)
let status=random_bytes(&mut out,513)
if status!=RandomStatus.Ok
    exit_status(1)
end
for i in 0..len(out)
    write_byte(out[i])
end
'''
        first=self.execute(source)
        second=self.execute(source)
        self.assertEqual(len(first),513)
        self.assertEqual(len(second),513)
        self.assertNotEqual(first,second)
        self.assertGreater(len(set(first)),1)

    def test_limits_and_zero_replace_prior(self):
        source=BASE+'''say random_bytes(&mut out,-1)==RandomStatus.InvalidLimit
say random_bytes(&mut out,65537)==RandomStatus.InvalidLimit
say_utf8(&out)
say random_bytes(&mut out,0)==RandomStatus.Ok
say len(out)
say random_bytes(&mut out,65536)==RandomStatus.Ok
say len(out)
say random_bytes(&mut out,1)==RandomStatus.Ok
say len(out)
'''
        expected=b"true true prior true 0 true 65536 true 1".split()
        self.assertEqual(self.execute(source).splitlines(),expected)
        if sys.platform.startswith("linux"):
            self.assertEqual(self.execute(source,tracked=True).splitlines(),expected)

    def test_count_evaluated_once_and_generic_status(self):
        source='''fn count(counter:&mut i64):i64
counter+=1
return 17
end
fn identity[T](value:T):T=value
'''+BASE+'''let calls=0
let status=identity[RandomStatus](random_bytes(&mut out,count(&mut calls)))
say status==RandomStatus.Ok
say calls
say len(out)
'''
        self.assertEqual(self.execute(source).splitlines(),b"true 1 17".split())

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux linker-wrap failure fixture")
    def test_partial_provider_failure_preserves_prior_and_frees_temp(self):
        # Only this test executable maps getentropy to an independent fixture.
        # It rejects incorrect chunk sizes, simulates successful first chunk
        # and partially written second chunk before reporting an error.
        wrapper=r'''#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <errno.h>
#include <stdlib.h>
static unsigned calls;
int __wrap_getentropy(void *buffer,size_t size) {
    ++calls;
    if (calls==1 && size==256) { memset(buffer,0x7a,size); return 0; }
    if (calls==2 && size==44) { memset(buffer,0x42,10); errno=EIO; return -1; }
    if (calls==3 && size==4) { memset(buffer,0x63,size); return 0; }
    abort();
}
'''
        source=BASE+'''say random_bytes(&mut out,-1)==RandomStatus.InvalidLimit
say random_bytes(&mut out,300)==RandomStatus.SourceError
say_utf8(&out)
say random_bytes(&mut out,0)==RandomStatus.Ok
say len(out)
say random_bytes(&mut out,4)==RandomStatus.Ok
say_utf8(&out)
'''
        self.assertEqual(self.execute(source,wrapper=wrapper).splitlines(),
                         b"true true prior true 0 true cccc".split())
