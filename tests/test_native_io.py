"""Alpha 12 recoverable bounded filesystem I/O and real IPv4 TCP exchange."""
from pathlib import Path
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC = next((c for c in ("clang", "gcc", "cc") if shutil.which(c)), None)
INPUTS = 'let p=bytes_from("127.0.0.1")\nlet req=bytes_from("ping")\nlet out=bytes_from("keep")\n'

class NativeIOTypeTests(unittest.TestCase):
    def test_exclusive_loan_and_effect_rejections(self):
        sources = [
            'let p=bytes_from("file")\ntry_read_file(&p,&mut p,32)\n',
            'let p=bytes_from("file")\nlet b=buffer(2)\ntry_read_file(&p,&b,32)\n',
            'let p=bytes_from("file")\nlet b=buffer(2)\ntry_write_file_new(&p,&mut b)\n',
            INPUTS + 'tcp_exchange(&p,80,&req,&mut req,32,100)\n',
            INPUTS + 'tcp_exchange(&p,80,&req,&out,32,100)\n',
            INPUTS + 'tcp_exchange(&p,true,&req,&mut out,32,100)\n',
            INPUTS + 'tcp_exchange(&p,80,&req,&mut out,32,true)\n',
            'fn f(p:&bytes,out:&mut bytes):bool\nrequires try_read_file(&p,&mut out,1)==FileStatus.Ok\nreturn true\nend\n',
            'fn f(p:&bytes,out:&mut bytes):bool\nrequires tcp_exchange(&p,80,&p,&mut out,1,1)==NetStatus.Ok\nreturn true\nend\n',
            'fn work(n:i64):i64\nlet p=bytes_from("x")\nlet r=buffer(1)\ntry_read_file(&p,&mut r,1)\nreturn n\nend\nlet a=parallel_pair(work,1,work,2)\n',
            'enum NetStatus\n Test\nend\n',
        ]
        for source in sources:
            with self.subTest(source=source), self.assertRaises(RivetError):
                emit_c(source)

    def test_network_feature_is_only_enabled_on_explicit_calls(self):
        self.assertNotIn("#define RIVET_NET 1\n", emit_c("say 42\n"))
        self.assertIn("#define RIVET_NET 1\n", emit_c(INPUTS + "tcp_exchange(&p,80,&req,&mut out,32,100)\n"))
        source = 'fn identity[T](x:T):T\nreturn x\nend\nsay identity[NetStatus](NetStatus.Ok)==NetStatus.Ok\n'
        self.assertIn("RV_NET_OK", emit_c(source))

@unittest.skipUnless(CC, "C compiler required")
class NativeIOExecutionTests(unittest.TestCase):
    def compile(self, source, root):
        executable = root / ("test.exe" if os.name == "nt" else "test")
        build_native(source, executable, compiler=CC)
        return executable

    def test_file_read_success_failure_empty_and_exclusive_write(self):
        source = '''let path=bytes_from("input.bin")
let contents=bytes_from("keep")
say try_read_file(&path,&mut contents,2)==FileStatus.TooLarge
say_utf8(&contents)
say try_read_file(&path,&mut contents,-1)==FileStatus.InvalidLimit
say_utf8(&contents)
let missing=bytes_from("missing.bin")
say try_read_file(&missing,&mut contents,8)==FileStatus.InputOpen
say_utf8(&contents)
say try_read_file(&path,&mut contents,4)==FileStatus.Ok
say len(contents)
let output=bytes_from("output.bin")
say try_write_file_new(&output,&contents)==FileStatus.Ok
say try_write_file_new(&output,&contents)==FileStatus.OutputCreate
let empty=bytes_from("empty.bin")
say try_read_file(&empty,&mut contents,0)==FileStatus.Ok
say len(contents)
let invalid=buffer(1)
say try_read_file(&invalid,&mut contents,1)==FileStatus.InvalidPath
'''
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            binary=b"\x00\xff\x80A"
            (root/"input.bin").write_bytes(binary)
            (root/"empty.bin").write_bytes(b"")
            x=self.compile(source,root)
            result=subprocess.run([str(x)],cwd=root,capture_output=True,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout.splitlines(),[b"true",b"keep",b"true",b"keep",b"true",b"keep",b"true",b"4",b"true",b"true",b"true",b"0",b"true"])
            self.assertEqual((root/"output.bin").read_bytes(),binary)
            self.assertEqual((root/"input.bin").read_bytes(),binary)

    def exchange(self, response, limit, timeout, status, delay=0):
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as listener, tempfile.TemporaryDirectory() as tmp:
            listener.bind(("127.0.0.1",0))
            listener.listen(1)
            listener.settimeout(8)
            port=listener.getsockname()[1]
            source=INPUTS+f'''let status=tcp_exchange(&p,{port},&req,&mut out,{limit},{timeout})
say status==NetStatus.{status}
say len(out)
for i in 0..len(out)
    say i64(out[i])
end
'''
            exe=self.compile(source,Path(tmp))
            observed=[]
            errors=[]
            def serve():
                try:
                    with listener.accept()[0] as peer:
                        peer.settimeout(5)
                        data=b""
                        while True:
                            block=peer.recv(4096)
                            if not block:break
                            data+=block
                        observed.append(data)
                        if delay:time.sleep(delay)
                        try:peer.sendall(response)
                        except (BrokenPipeError,ConnectionResetError):pass
                except Exception as exc:errors.append(exc)
            worker=threading.Thread(target=serve,daemon=True)
            worker.start()
            result=subprocess.run([str(exe)],capture_output=True,timeout=8)
            worker.join(8)
            self.assertFalse(worker.is_alive())
            self.assertFalse(errors,errors)
            self.assertEqual(observed,[b"ping"])
            self.assertEqual(result.returncode,0,result.stderr)
            return result.stdout.splitlines()

    def test_real_tcp_binary_response_and_exact_limit(self):
        self.assertEqual(self.exchange(b"\x00\xffABC",5,3000,"Ok"),
                         [b"true",b"5",b"0",b"255",b"65",b"66",b"67"])

    def test_real_tcp_over_limit_preserves_previous_response(self):
        self.assertEqual(self.exchange(b"abcdef",3,3000,"TooLarge"),
                         [b"true",b"4",b"107",b"101",b"101",b"112"])

    def test_real_tcp_deadline_preserves_previous_response(self):
        self.assertEqual(self.exchange(b"late",8,300,"Timeout",delay=0.7),
                         [b"true",b"4",b"107",b"101",b"101",b"112"])

    def test_invalid_network_inputs_and_refused_connection(self):
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as unavailable,tempfile.TemporaryDirectory() as tmp:
            unavailable.bind(("127.0.0.1",0)) # reserve an ephemeral loopback endpoint during compilation
            port=unavailable.getsockname()[1]
            source=INPUTS+f'''let host=bytes_from("localhost")
say tcp_exchange(&host,80,&req,&mut out,8,50)==NetStatus.InvalidAddress
say tcp_exchange(&p,0,&req,&mut out,8,50)==NetStatus.InvalidPort
say tcp_exchange(&p,80,&req,&mut out,-1,50)==NetStatus.InvalidLimit
say tcp_exchange(&p,80,&req,&mut out,8,0)==NetStatus.InvalidTimeout
say tcp_exchange(&p,{port},&req,&mut out,8,5000)==NetStatus.ConnectError
say_utf8(&out)
'''
            exe=self.compile(source,Path(tmp))
            # A bound, non-listening socket may drop SYNs on Windows; test a
            # genuinely closed loopback port with time for the OS to report refusal.
            unavailable.close()
            result=subprocess.run([str(exe)],capture_output=True,timeout=8)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout.splitlines(),[b"true"]*5+[b"keep"])

if __name__=="__main__":
    unittest.main()
