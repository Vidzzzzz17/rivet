"""Owned asynchronous direct children: lifecycle, cleanup, and output status."""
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
BASE="""let h=process_handle()
let path=bytes_from("relative")
let args:Vec[bytes]=vec()
let code=91
"""

class ProcessHandleChecks(unittest.TestCase):
    def test_types_ownership_effects(self):
        for s in (
            BASE+"say process_start(&h,&path,&args)==ProcessState.Ok\n",
            BASE+"say process_start(&mut h,&mut path,&args)==ProcessState.Ok\n",
            BASE+"say process_poll(&mut h,&code)==ProcessState.Ok\n",
            BASE+"say process_wait(&mut h,true,&mut code)==ProcessState.Ok\n",
            BASE+"let m=move(h)\nsay process_is_open(&h)\n",
            "let v:Vec[ProcessHandle]=vec()\n",
            "struct Bad\nfield h:ProcessHandle\nend\n",
            "fn f(h:&ProcessHandle):i64\nrequires process_is_open(&h)\nreturn 1\nend\n",
            "fn f(n:i64):i64\nlet h=process_handle()\nreturn n\nend\nlet p=parallel_pair(f,1,f,2)\n",
            """fn handler(req:&bytes,res:&mut bytes):bool
let h=process_handle()
return true
end
let host=bytes_from("127.0.0.1")
say tcp_serve(&host,1234,handler,1,4,4,100)==ServerStatus.Ok
""",
        ):
            with self.subTest(source=s),self.assertRaises(RivetError): emit_c(s)
        with self.assertRaises(RivetError):
            emit_library("fn f(n:i64):i64\nlet h=process_handle()\nreturn n\nend\n",["f"])
        emit_c("fn identity[T](s:T):T=s\nlet s=identity[ProcessState](ProcessState.Ok)\nsay s==ProcessState.Ok\n")

@unittest.skipUnless(CC,"native C compiler required")
class ProcessHandleExecution(unittest.TestCase):
    def build(self,root,name,source):
        exe=root/(name+(".exe" if os.name=="nt" else ""))
        if sys.platform.startswith("linux") and "process_handle(" in source:
            c=root/(name+".c");c.write_text(emit_c(source),encoding="utf-8")
            subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP","-fsanitize=undefined",
                            "-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=60)
        else: build_native(source,exe,compiler=CC)
        return exe

    def test_async_wait_poll_move_reuse_and_terminate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            slow=self.build(root,"slow","sleep_ms(10000)\nexit_status(37)\n")
            fast=self.build(root,"fast","exit_status(42)\n")
            parent=self.build(root,"parent",'''let slow=arg_bytes(0)
let fast=arg_bytes(1)
let a:Vec[bytes]=vec()
let h=process_handle()
let code=91
say process_is_open(&h)
say process_poll(&mut h,&mut code)==ProcessState.Closed
say process_terminate(&mut h)==ProcessState.Closed
say process_start(&mut h,&slow,&a)==ProcessState.Ok
say process_start(&mut h,&fast,&a)==ProcessState.AlreadyOpen
say process_is_open(&h)
say process_poll(&mut h,&mut code)==ProcessState.Running
say process_wait(&mut h,10,&mut code)==ProcessState.Timeout
say process_wait(&mut h,-1,&mut code)==ProcessState.InvalidTimeout
say code
let moved=move(h)
say process_is_open(&moved)
say process_terminate(&mut moved)==ProcessState.Ok
say process_is_open(&moved)
say process_start(&mut moved,&fast,&a)==ProcessState.Ok
say process_wait(&mut moved,5000,&mut code)==ProcessState.Ok
say code
say process_is_open(&moved)
say process_poll(&mut moved,&mut code)==ProcessState.Closed
say code
''')
            p=subprocess.run([str(parent),str(slow),str(fast)],cwd=root,capture_output=True,timeout=15)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),b"false true true true true true true true true 91 true true false true true 42 false true 42".split())

    def test_scope_drop_reaps_direct_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);slow=self.build(root,"slow","sleep_ms(10000)\nexit_status(7)\n")
            parent=self.build(root,"dropper",'''let path=arg_bytes(0)
let args:Vec[bytes]=vec()
if true
    let child=process_handle()
    say process_start(&mut child,&path,&args)==ProcessState.Ok
    say process_is_open(&child)
end
say "clean"
''')
            p=subprocess.run([str(parent),str(slow)],cwd=root,capture_output=True,timeout=6)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),b"true true clean".split())

    def test_invalid_start_preserves_closed_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            parent=self.build(root,"invalid",BASE+'''say process_start(&mut h,&path,&args)==ProcessState.InvalidPath
say process_is_open(&h)
let missing=arg_bytes(0)
say process_start(&mut h,&missing,&args)==ProcessState.SpawnError
say process_is_open(&h)
say code
''')
            p=subprocess.run([str(parent),str(root/("missing.exe" if os.name=="nt" else "missing"))],cwd=root,capture_output=True,timeout=10)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),b"true false true false 91".split())

    @unittest.skipIf(os.name=="nt","POSIX signal fixture")
    def test_signal_reaped_and_output_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);c=root/"signal.c";child=root/"signal"
            c.write_text("#include <signal.h>\nint main(void){raise(SIGTERM);return 1;}\n",encoding="utf-8")
            subprocess.run([CC,str(c),"-o",str(child)],check=True,timeout=60)
            parent=self.build(root,"signal-parent",'''let path=arg_bytes(0)
let args:Vec[bytes]=vec()
let h=process_handle()
let code=91
say process_start(&mut h,&path,&args)==ProcessState.Ok
say process_wait(&mut h,5000,&mut code)==ProcessState.Signaled
say code
say process_is_open(&h)
''')
            p=subprocess.run([str(parent),str(child)],cwd=root,capture_output=True,timeout=10)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),b"true true 91 false".split())

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux OS reaping and descriptor fixture")
    def test_repeated_child_lifecycle_os_reaping(self):
        """Check actual kernel child state, rather than just Rivet handle flags."""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/"lifecycle.c"; exe=root/"lifecycle"
            fixture=emit_c("let h=process_handle()\nsay process_is_open(&h)\n")
            harness=r'''
#undef main
#include <assert.h>
#include <dirent.h>
static int fd_count(void) {
    DIR *d=opendir("/proc/self/fd"); assert(d);
    int count=0; while(readdir(d)) ++count;
    assert(closedir(d)==0); return count;
}
static void no_child(pid_t p) {
    int status=0; errno=0;
    assert(waitpid(p,&status,WNOHANG)==-1 && errno==ECHILD);
}
int main(void) {
    rv_buffer fast={(uint8_t*)"/bin/true",9,9};
    rv_buffer slow={(uint8_t*)"/bin/sleep",10,10};
    rv_buffer arg={(uint8_t*)"30",2,2};
    rv_buffer args={(uint8_t*)&arg,1,1}, empty={0};
    int baseline=fd_count();
    for (int n=0; n<64; ++n) {
        rv_process_handle h[4]={{0}};
        pid_t p[4];
        for(int i=0;i<4;++i) {
            assert(rv_process_start(&h[i], i<2?&fast:&slow, i<2?&empty:&args)==RV_CHILD_OK);
            p[i]=h[i].native;
        }
        int64_t out=-7;
        assert(rv_process_wait(&h[0],5000,&out)==RV_CHILD_OK && out==0);
        no_child(p[0]);
        rv_process_handle moved=rv_process_take(&h[1],1);
        assert(!h[1].open && moved.open);
        assert(rv_process_wait(&moved,5000,&out)==RV_CHILD_OK && out==0);
        no_child(p[1]);
        out=123;
        assert(rv_process_wait(&h[2],1,&out)==RV_CHILD_TIMEOUT && out==123);
        assert(rv_process_terminate(&h[2])==RV_CHILD_OK);
        no_child(p[2]);
        rv_process_drop(&h[3]);
        no_child(p[3]);
        assert(!h[0].open && !h[1].open && !h[2].open && !h[3].open && !moved.open);
        assert(rv_process_live==0 && fd_count()==baseline);
    }
    rv_process_handle external={0};
    assert(rv_process_start(&external,&fast,&empty)==RV_CHILD_OK);
    int status=0; assert(waitpid(external.native,&status,0)==external.native);
    int64_t sentinel=99;
    assert(rv_process_wait(&external,0,&sentinel)==RV_CHILD_CONTROL_ERROR);
    assert(!external.open && sentinel==99 && rv_process_live==0 && fd_count()==baseline);
    puts("PASS: 256 actual child launches; OS reaping, ownership moves, timeout, termination, drop, descriptor balance, external reaper fail-closed.");
    return 0;
}
'''
            source.write_text("#define main rivet_fixture_main\n"+fixture+harness,encoding="utf-8")
            subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP","-fsanitize=undefined",
                            "-fno-sanitize-recover=all",str(source),"-o",str(exe)],check=True,timeout=60)
            result=subprocess.run([str(exe)],capture_output=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn(b"256 actual child launches",result.stdout)
