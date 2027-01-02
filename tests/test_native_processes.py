"""Bounded direct child process execution; real argv and cleanup fixtures."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from rivet.errors import RivetError
from rivet.native import build_native, emit_c, emit_library

CC=next((x for x in ("clang","gcc","cc") if shutil.which(x)),None)
BASE="""let path=bytes_from("relative")
let args:Vec[bytes]=vec()
let code=91
"""

class ProcessChecks(unittest.TestCase):
    def test_types_and_effects(self):
        for source in (
            BASE+"say process_run(&path,&args,true,&mut code)==ProcessStatus.Ok\n",
            BASE+"say process_run(&path,&args,10,&code)==ProcessStatus.Ok\n",
            BASE+"say process_run(&path,args,10,&mut code)==ProcessStatus.Ok\n",
            BASE+"say process_run(&path,&args,resize(&mut path,2),&mut code)==ProcessStatus.Ok\n",
            "fn f(p:&bytes,a:&Vec[bytes],n:&mut i64):i64\nrequires process_run(&p,&a,10,&mut n)==ProcessStatus.Ok\nreturn 1\nend\n",
            "fn f(n:i64):i64\nlet a:Vec[bytes]=vec()\nlet path=bytes_from(\"/bin/true\")\nlet code=0\nlet s=process_run(&path,&a,100,&mut code)\nreturn code\nend\nlet p=parallel_pair(f,1,f,2)\n",
            """fn handler(req:&bytes,res:&mut bytes):bool
let a:Vec[bytes]=vec()
let code=0
return process_run(&req,&a,100,&mut code)==ProcessStatus.Ok
end
let host=bytes_from("127.0.0.1")
say tcp_serve(&host,1234,handler,1,64,64,100)==ServerStatus.Ok
""",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError): emit_c(source)
        with self.assertRaises(RivetError):
            emit_library("fn f(n:i64):i64\nlet a:Vec[bytes]=vec()\nlet p=bytes_from(\"/bin/true\")\nlet code=0\nlet s=process_run(&p,&a,100,&mut code)\nreturn code\nend\n",["f"])
        emit_c("fn identity[T](x:T):T=x\nlet status=identity[ProcessStatus](ProcessStatus.Ok)\nsay status==ProcessStatus.Ok\n")

@unittest.skipUnless(CC,"native C compiler required")
class ProcessExecution(unittest.TestCase):
    def build(self,root,name,source):
        exe=root/(name+(".exe" if os.name=="nt" else ""))
        if sys.platform.startswith("linux") and "process_run(" in source:
            c=root/(name+".c");c.write_text(emit_c(source),encoding="utf-8")
            subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP","-fsanitize=undefined",
                            "-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=60)
        else:
            build_native(source,exe,compiler=CC)
        return exe

    def test_real_argv_and_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            child=self.build(root,"child with space",'''let out=arg_bytes(0)
let data=buffer(0)
for i in 1..arg_count()
    let a=arg_bytes(i)
    append_bytes(&mut data,&a)
    let delim=buffer(1)
    append_bytes(&mut data,&delim)
end
write_file_new(&out,&data)
exit_status(37)
''')
            # Use the parent's actual argv for literal Unicode, quotes and
            # backslashes; parent constructs the explicit vector bytewise.
            user_args=["output.bin","", "with spaces", 'quote"inside', "slash\\", "mix"+'\\'+'"'+"end", "नमस्ते", ";&literal"]
            parent=self.build(root,"parent",'''let path=arg_bytes(0)
let args:Vec[bytes]=vec()
for i in 1..arg_count()
    let value=arg_bytes(i)
    push(&mut args,move(value))
end
let code=91
say process_run(&path,&args,10000,&mut code)==ProcessStatus.Ok
say code
say len(args)
''')
            p=subprocess.run([str(parent),str(child),*user_args],cwd=root,capture_output=True,timeout=20)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),b"true 37 8".split())
            self.assertEqual((root/"output.bin").read_bytes(),b"".join(a.encode()+b"\0" for a in user_args[1:]))

    def test_invalid_and_timeout_preserve_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            child=self.build(root,"slow",'''sleep_ms(10000)
let p=bytes_from("too-late")
let b=bytes_from("bad")
write_file_new(&p,&b)
''')
            parent=self.build(root,"control",'''let path=arg_bytes(0)
let badpath=bytes_from("relative")
let missing=arg_bytes(1)
let args:Vec[bytes]=vec()
let code=91
say process_run(&badpath,&args,100,&mut code)==ProcessStatus.InvalidPath
say process_run(&path,&args,0,&mut code)==ProcessStatus.InvalidTimeout
say process_run(&missing,&args,1000,&mut code)==ProcessStatus.SpawnError
let bad=buffer(513)
push(&mut args,move(bad))
say process_run(&path,&args,100,&mut code)==ProcessStatus.InvalidArgs
let removed=pop(&mut args)
let nul=buffer(1)
push(&mut args,move(nul))
say process_run(&path,&args,100,&mut code)==ProcessStatus.InvalidArgs
let removed2=pop(&mut args)
say process_run(&path,&args,250,&mut code)==ProcessStatus.Timeout
say code
''')
            before=time.monotonic()
            p=subprocess.run([str(parent),str(child),str(root/("missing.exe" if os.name=="nt" else "missing"))],cwd=root,capture_output=True,timeout=18)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),b"true true true true true true 91".split())
            self.assertLess(time.monotonic()-before,8)
            self.assertFalse((root/"too-late").exists())

    @unittest.skipIf(os.name=="nt","POSIX descriptor inheritance and signal fixture")
    def test_nonstdio_descriptor_closed_and_signal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);c=root/"check.c";child=root/"check"
            c.write_text(r'''
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <signal.h>
int main(int argc,char **argv) {
    if (argc==1) { raise(SIGTERM); return 90; }
    int fd=atoi(argv[1]);
    return fcntl(fd,F_GETFD)==-1 && errno==EBADF ? 42 : 91;
}
''',encoding="utf-8")
            subprocess.run([CC,str(c),"-o",str(child)],check=True,timeout=60)
            parent=self.build(root,"check-parent",'''let path=arg_bytes(0)
let args:Vec[bytes]=vec()
let value=arg_bytes(1)
push(&mut args,move(value))
let code=91
say process_run(&path,&args,1000,&mut code)==ProcessStatus.Ok
say code
let rem=pop(&mut args)
say process_run(&path,&args,1000,&mut code)==ProcessStatus.Signaled
say code
''')
            with (root/"private").open("wb") as f:
                p=subprocess.run([str(parent),str(child),str(f.fileno())],cwd=root,pass_fds=(f.fileno(),),capture_output=True,timeout=10)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),b"true 42 true 42".split())
