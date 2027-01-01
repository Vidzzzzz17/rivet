"""Native listening sockets, programmable responses, limits and cleanup."""
import errno
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC = next((c for c in ("clang", "gcc", "cc") if shutil.which(c)), None)
HANDLER = """fn reverse_bytes(request:&bytes, reply:&mut bytes):bool
    resize(&mut reply,len(request))
    for i in 0..len(request)
        reply[i]=request[len(request)-1-i]
    end
    return true
end
"""
HOST = 'let host=bytes_from("127.0.0.1")\n'

def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1",0))
        return s.getsockname()[1]

def connect_to(port, proc, timeout=4):
    # The first successful connection is an actual test request, never a
    # health probe that would consume one of the server's bounded slots.
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if proc.poll() is not None:
            raise AssertionError("native server exited before accepting")
        try:
            return socket.create_connection(("127.0.0.1",port),timeout=0.25)
        except (ConnectionRefusedError, TimeoutError):
            time.sleep(0.015)
    raise AssertionError("native server failed to listen")

def exchange(port, proc, data, *, fragments=False, oversized=False):
    with connect_to(port,proc) as sock:
        sock.settimeout(5)
        if fragments:
            for offset in range(0,len(data),19):
                sock.sendall(data[offset:offset+19])
        else:
            sock.sendall(data)
        try:
            sock.shutdown(socket.SHUT_WR)
        except OSError as exc:
            # A server rejecting an oversized request can close before the
            # client half-closes. Do not tolerate this on successful exchanges.
            if not oversized or (exc.errno != errno.ENOTCONN and
                                  getattr(exc, "winerror", None) != 10057):
                raise
            return b""
        reply=bytearray()
        while True:
            block=sock.recv(8192)
            if not block:
                return bytes(reply)
            reply.extend(block)

class ServerTypeTests(unittest.TestCase):
    def test_wrong_handler_signature_and_explicit_types(self):
        for source in (
            HOST+'tcp_serve(&host,9000,missing,1,8,8,100)\n',
            'fn wrong(x:i64):i64 = x\n'+HOST+'tcp_serve(&host,9000,wrong,1,8,8,100)\n',
            HANDLER+HOST+'tcp_serve(&mut host,9000,reverse_bytes,1,8,8,100)\n',
            HANDLER+HOST+'tcp_serve(&host,true,reverse_bytes,1,8,8,100)\n',
            HANDLER+HOST+'tcp_serve(&host,9000,reverse_bytes,1,8,8,true)\n',
            HANDLER+HOST+'tcp_serve(&host,9000,reverse_bytes,1,8,100)\n',
            'enum ServerStatus\nOther\nend\n',
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)

    def test_callback_and_transitive_effect_rejections(self):
        effects=(
            'say 1\n',
            'say_utf8(&request)\n',
            'write_byte(u8(65))\n',
            'let path=bytes_from("x")\ntry_read_file(&path,&mut reply,1)\n',
            'let host=bytes_from("127.0.0.1")\ntcp_exchange(&host,80,&request,&mut reply,1,1)\n',
        )
        for effect in effects:
            source='fn indirect(request:&bytes,reply:&mut bytes):bool\n'+effect+'return true\nend\n'
            source+='fn handler(request:&bytes,reply:&mut bytes):bool\nreturn indirect(&request,&mut reply)\nend\n'
            source+=HOST+'tcp_serve(&host,9000,handler,1,8,8,100)\n'
            with self.subTest(effect=effect),self.assertRaises(RivetError):
                emit_c(source)
        forbidden=HANDLER+'''fn f(host:&bytes):bool
requires tcp_serve(&host,9000,reverse_bytes,1,8,8,100)==ServerStatus.Ok
return true
end
'''
        with self.assertRaises(RivetError):emit_c(forbidden)

    def test_server_status_is_separate_and_network_flag(self):
        self.assertNotIn("#define RIVET_NET 1\n",emit_c("say ServerStatus.Ok==ServerStatus.Ok\n"))
        self.assertIn("#define RIVET_NET 1\n",emit_c(HANDLER+HOST+"say tcp_serve(&host,9000,reverse_bytes,1,8,8,100)==ServerStatus.Ok\n"))
        # Existing exhaustive client status matches retain their variant list.
        cases=("Ok","InvalidAddress","InvalidPort","InvalidLimit","InvalidTimeout","SocketError",
               "ConnectError","SendError","ReceiveError","TooLarge","Timeout")
        emit_c("match NetStatus.Ok\n"+"".join("case NetStatus."+tag+"\nsay 1\n" for tag in cases)+"end\n")

@unittest.skipUnless(CC,"C compiler required")
class NativeServerTests(unittest.TestCase):
    def compile(self,source,root,name="server",module=None):
        exe=root/(name+(".exe" if os.name=="nt" else ""))
        if module is not None:
            filename=str(root/"main.rvt")
            (root/"main.rvt").write_text(source,encoding="utf-8")
            (root/"handler.rvt").write_text(module,encoding="utf-8")
            build_native(source,exe,filename=filename,module_root=root,compiler=CC)
        else:
            build_native(source,exe,compiler=CC)
        return exe

    def server(self, exe, interaction):
        with subprocess.Popen([str(exe)],stdout=subprocess.PIPE,stderr=subprocess.PIPE) as proc:
            try:
                result=interaction(proc)
                out,err=proc.communicate(timeout=12)
                self.assertEqual(proc.returncode,0,err)
                self.assertEqual(err,b"")
                self.assertEqual(out.splitlines(),[b"true"])
                return result
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()

    def test_three_sequential_requests_binary_empty_exact_limit(self):
        port=free_port()
        with tempfile.TemporaryDirectory() as tmp:
            source=HANDLER+HOST+f"say tcp_serve(&host,{port},reverse_bytes,3,65536,65536,8000)==ServerStatus.Ok\n"
            exe=self.compile(source,Path(tmp))
            binary=bytes(range(256))*256
            def interact(proc):
                return [exchange(port,proc,binary,fragments=True),exchange(port,proc,b""),exchange(port,proc,b"hello")]
            self.assertEqual(self.server(exe,interact),[binary[::-1],b"",b"olleh"])

    def test_native_client_interoperability_and_imported_handler(self):
        port=free_port()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            source='import "handler.rvt" as h\n'+HOST+f"say tcp_serve(&host,{port},h.reverse_bytes,2,64,64,8000)==ServerStatus.Ok\n"
            exe=self.compile(source,root,module=HANDLER)
            client=self.compile(HOST+f'''let req=bytes_from("native client")
let reply=bytes_from("keep")
say tcp_exchange(&host,{port},&req,&mut reply,64,5000)==NetStatus.Ok
say_utf8(&reply)
''',root,name="client")
            def interact(proc):
                self.assertEqual(exchange(port,proc,b"ready"),b"ydaer")
                p=subprocess.run([str(client)],capture_output=True,timeout=8)
                self.assertEqual(p.returncode,0,p.stderr)
                self.assertEqual(p.stdout.splitlines(),[b"true",b"tneilc evitan"])
            self.server(exe,interact)

    def test_request_limit_and_rejected_handler_and_reply_limit(self):
        cases=[
            (HANDLER,3,32,b"abcd","TooLarge"),
            (HANDLER,32,3,b"abcd","ReplyTooLarge"),
            ("fn reverse_bytes(request:&bytes,reply:&mut bytes):bool\nreturn false\nend\n",32,32,b"abcd","HandlerRejected"),
            (HANDLER,0,0,b"","Ok"),
        ]
        for handler,rq,rp,data,status in cases:
            with self.subTest(status=status),tempfile.TemporaryDirectory() as tmp:
                port=free_port()
                exe=self.compile(handler+HOST+f"say tcp_serve(&host,{port},reverse_bytes,1,{rq},{rp},5000)==ServerStatus.{status}\n",Path(tmp))
                def interact(proc):
                    try:
                        return exchange(port,proc,data,oversized=status=="TooLarge")
                    except (ConnectionResetError,BrokenPipeError):
                        self.assertNotEqual(status,"Ok")
                        return b""
                self.assertEqual(self.server(exe,interact),b"")

    def test_read_deadline_covers_partial_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            port=free_port()
            exe=self.compile(HANDLER+HOST+f"say tcp_serve(&host,{port},reverse_bytes,1,8,8,700)==ServerStatus.Timeout\n",Path(tmp))
            def interact(proc):
                with connect_to(port,proc) as sock:
                    sock.sendall(b"x")
                    # No half-close: request is incomplete and must time out.
                    sock.settimeout(3)
                    start=time.monotonic()
                    try:self.assertEqual(sock.recv(1),b"")
                    except ConnectionResetError:pass
                    self.assertLess(time.monotonic()-start,2.8)
            self.server(exe,interact)

    def test_accept_deadline_and_total_invocation_deadline(self):
        port=free_port()
        with tempfile.TemporaryDirectory() as tmp:
            exe=self.compile(HANDLER+HOST+f"say tcp_serve(&host,{port},reverse_bytes,2,8,8,1000)==ServerStatus.Timeout\n",Path(tmp))
            def interact(proc):
                self.assertEqual(exchange(port,proc,b"one"),b"eno")
                # The second request never arrives; accept is bounded too.
            self.server(exe,interact)
        with tempfile.TemporaryDirectory() as tmp:
            port=free_port()
            exe=self.compile(HANDLER+HOST+f"say tcp_serve(&host,{port},reverse_bytes,1,8,8,100)==ServerStatus.Timeout\n",Path(tmp))
            p=subprocess.run([str(exe)],capture_output=True,timeout=4)
            self.assertEqual((p.returncode,p.stdout.splitlines(),p.stderr),(0,[b"true"],b""))

    def test_invalid_parameters_and_bind_collision(self):
        with tempfile.TemporaryDirectory() as tmp,socket.socket() as occupied:
            occupied.bind(("127.0.0.1",0));occupied.listen(1)
            port=occupied.getsockname()[1]
            src=HANDLER+HOST+f'''let invalid=bytes_from("localhost")
say tcp_serve(&invalid,{port},reverse_bytes,1,8,8,100)==ServerStatus.InvalidAddress
say tcp_serve(&host,0,reverse_bytes,1,8,8,100)==ServerStatus.InvalidPort
say tcp_serve(&host,{port},reverse_bytes,129,8,8,100)==ServerStatus.InvalidCount
say tcp_serve(&host,{port},reverse_bytes,1,-1,8,100)==ServerStatus.InvalidLimit
say tcp_serve(&host,{port},reverse_bytes,1,8,16777217,100)==ServerStatus.InvalidLimit
say tcp_serve(&host,{port},reverse_bytes,1,8,8,0)==ServerStatus.InvalidTimeout
say tcp_serve(&host,{port},reverse_bytes,1,8,8,100)==ServerStatus.BindError
'''
            exe=self.compile(src,Path(tmp))
            p=subprocess.run([str(exe)],capture_output=True,timeout=5)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(p.stdout.splitlines(),[b"true"]*7)

    def test_listener_can_rebind_after_accept_timeout(self):
        port=free_port()
        with tempfile.TemporaryDirectory() as tmp:
            src=HANDLER+HOST+f'''say tcp_serve(&host,{port},reverse_bytes,1,8,8,100)==ServerStatus.Timeout
say tcp_serve(&host,{port},reverse_bytes,1,8,8,100)==ServerStatus.Timeout
'''
            exe=self.compile(src,Path(tmp))
            p=subprocess.run([str(exe)],capture_output=True,timeout=3)
            self.assertEqual((p.returncode,p.stdout.splitlines(),p.stderr),(0,[b"true"]*2,b""))

if __name__=="__main__":
    unittest.main()
