"""Real persistent native TCP ownership and bounded loopback operations."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)

class SocketHandleChecks(unittest.TestCase):
    def test_owned_socket_rejections(self):
        for source in (
            "let h=socket_handle()\nlet copy=h\n",
            "let h=socket_handle()\nlet other=move(h)\nsay socket_is_open(&h)\n",
            "let h=socket_handle()\nlet other=move(h)\nlet again=move(h)\n",
            "let h=socket_handle()\nsay socket_close(&h)==SocketStatus.Ok\n",
            "fn f(h:&mut SocketHandle):SocketHandle=move(h)\n",
            "let v:Vec[SocketHandle]=vec()\n",
            "struct Box\nfield h:SocketHandle\nend\n",
            "enum E\nSome(SocketHandle)\nNone\nend\n",
            "fn id[T:Scalar](x:T):T=x\nlet h=socket_handle()\nlet b=id[SocketHandle](move(h))\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)

    def test_effect_restrictions_and_pure_state(self):
        for source in (
            "fn f(h:&mut SocketHandle):i64\nrequires socket_close(&mut h)==SocketStatus.Ok\nreturn 1\nend\n",
            "fn worker(x:i64):i64\nlet h=socket_handle()\nreturn x\nend\nsay parallel_pair(worker,1,worker,2)[0]\n",
            "fn handler(request:&bytes,reply:&mut bytes):bool\nlet h=socket_handle()\nreturn true\nend\nlet host=bytes_from(\"127.0.0.1\")\nsay tcp_serve(&host,80,handler,1,1,1,100)==ServerStatus.Ok\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)
        self.assertIn("#define RIVET_NET",emit_c("fn f(h:&SocketHandle):i64\nrequires socket_is_open(&h)\nreturn 1\nend\n"))
        variants=("Ok","Closed","AlreadyOpen","InvalidAddress","InvalidPort","InvalidLimit",
                  "InvalidTimeout","SocketError","ConnectError","SendError","ReceiveError",
                  "Timeout","Eof","WriteClosed","CloseError")
        emit_c("match SocketStatus.Closed\n"+"".join("case SocketStatus."+x+"\nsay 1\n" for x in variants)+"end\n")

@unittest.skipUnless(CC,"C compiler required")
class SocketHandleExecution(unittest.TestCase):
    def run_source(self,source,tracked=True):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            exe=root/("test.exe" if os.name=="nt" else "test")
            if tracked:
                c=root/"test.c"
                c.write_text(emit_c(source),encoding="utf-8")
                flags=["-lws2_32"] if os.name=="nt" else []
                if os.name!="nt" and os.uname().sysname=="Linux": flags += ["-fsanitize=undefined","-fno-sanitize-recover=all"]
                subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP",str(c),"-o",str(exe),*flags],check=True,timeout=30)
            else:
                build_native(source,exe,compiler=CC)
            result=subprocess.run([str(exe)],capture_output=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stderr,b"")
            return result.stdout.splitlines()

    def server(self,family,host,callback,program):
        with socket.socket(family,socket.SOCK_STREAM) as listener:
            try:
                listener.bind((host,0))
            except OSError as e:
                if family==socket.AF_INET6: self.skipTest(f"IPv6 loopback unavailable: {e}")
                raise
            listener.listen(4)
            listener.settimeout(12)
            errors=[]
            def run():
                try: callback(listener)
                except BaseException as e: errors.append(e)
            thread=threading.Thread(target=run,daemon=True)
            thread.start()
            try:
                result=self.run_source(program(listener.getsockname()[1]))
            finally:
                thread.join(13)
            self.assertFalse(thread.is_alive(),"loopback server did not finish")
            if errors: raise errors[0]
            return result

    def test_closed_and_invalid_inputs(self):
        src="""let h=socket_handle()
let data=bytes_from("old")
let host=bytes_from("127.0.0.1")
let bad=bytes_from("localhost")
let mapped=bytes_from("::ffff:127.0.0.1")
say not socket_is_open(&h)
say socket_read(&mut h,&mut data,8,100)==SocketStatus.Closed
say socket_send(&mut h,&data,100)==SocketStatus.Closed
say socket_shutdown_write(&mut h)==SocketStatus.Closed
say socket_close(&mut h)==SocketStatus.Closed
say socket_connect(&bad,80,&mut h,100)==SocketStatus.InvalidAddress
say socket_connect(&mapped,80,&mut h,100)==SocketStatus.InvalidAddress
say socket_connect(&host,0,&mut h,100)==SocketStatus.InvalidPort
say socket_connect(&host,80,&mut h,0)==SocketStatus.InvalidTimeout
say not socket_is_open(&h)
say_utf8(&data)
"""
        self.assertEqual(self.run_source(src),[b"true"]*10+[b"old"])

    def exchange(self,family,host):
        def accept(listener):
            with listener.accept()[0] as peer:
                peer.settimeout(5)
                request=b""
                while True:
                    part=peer.recv(1024)
                    if not part: break
                    request+=part
                self.assertEqual(request,b"alpha beta")
                peer.sendall(b"xyz")
        def program(port):
            return f"""fn keep[T](v:T):T=move(v)
fn connect_socket(h:&mut SocketHandle,host:&bytes):bool=socket_connect(&host,{port},&mut h,5000)==SocketStatus.Ok
fn borrow(h:&mut SocketHandle):&mut SocketHandle from h
return &mut h
end
let host=bytes_from("{host}")
let h=socket_handle()
say connect_socket(&mut h,&host)
say socket_connect(&host,{port},&mut h,100)==SocketStatus.AlreadyOpen
let moved=keep[SocketHandle](move(h))
let a=bytes_from("alpha ")
let b=bytes_from("beta")
let out=bytes_from("old")
if true
let alias=borrow(&mut moved)
say socket_send(&mut alias,&a,5000)==SocketStatus.Ok
say socket_send(&mut alias,&b,5000)==SocketStatus.Ok
say socket_shutdown_write(&mut alias)==SocketStatus.Ok
say socket_shutdown_write(&mut alias)==SocketStatus.WriteClosed
say socket_send(&mut alias,&a,100)==SocketStatus.WriteClosed
end
say socket_read(&mut moved,&mut out,0,100)==SocketStatus.InvalidLimit
say socket_read(&mut moved,&mut out,1,0)==SocketStatus.InvalidTimeout
say_utf8(&out)
let total=0
while true
let st=socket_read(&mut moved,&mut out,1,5000)
if st==SocketStatus.Eof
break
end
say st==SocketStatus.Ok
say_utf8(&out)
total=total+len(out)
end
say total
say len(out)
say socket_read(&mut moved,&mut out,1,100)==SocketStatus.Eof
say socket_close(&mut moved)==SocketStatus.Ok
say not socket_is_open(&moved)
"""
        self.assertEqual(self.server(family,host,accept,program),
                         [b"true"]*9+[b"old",b"true",b"x",b"true",b"y",b"true",b"z",b"3",b"0"]+[b"true"]*3)

    def test_ipv4_multichunk_half_close_move_and_borrow(self):
        self.exchange(socket.AF_INET,"127.0.0.1")

    def test_ipv6_multichunk_half_close_move_and_borrow(self):
        self.exchange(socket.AF_INET6,"::1")

    def test_read_timeout_preserves_data_and_connection(self):
        def accept(listener):
            with listener.accept()[0] as peer:
                peer.settimeout(5)
                self.assertEqual(peer.recv(1),b"!")
                peer.sendall(b"answer")
        def program(port):
            return f"""let host=bytes_from("127.0.0.1")
let h=socket_handle()
let out=bytes_from("unchanged")
let trigger=bytes_from("!")
say socket_connect(&host,{port},&mut h,5000)==SocketStatus.Ok
say socket_read(&mut h,&mut out,64,50)==SocketStatus.Timeout
say_utf8(&out)
say socket_is_open(&h)
say socket_send(&mut h,&trigger,5000)==SocketStatus.Ok
let total=0
while true
let st=socket_read(&mut h,&mut out,1,5000)
if st==SocketStatus.Eof
break
end
say st==SocketStatus.Ok
total=total+len(out)
end
say total
"""
        self.assertEqual(self.server(socket.AF_INET,"127.0.0.1",accept,program),
                         [b"true",b"true",b"unchanged"]+[b"true"]*8+[b"6"])

    def test_normal_scope_and_return_drop_then_reopen(self):
        def accept(listener):
            for _ in range(3):
                with listener.accept()[0] as peer:
                    peer.settimeout(5)
                    self.assertEqual(peer.recv(1),b"")
        def program(port):
            return f"""fn f(host:&bytes):bool
let h=socket_handle()
return socket_connect(&host,{port},&mut h,5000)==SocketStatus.Ok
end
let host=bytes_from("127.0.0.1")
say f(&host)
let h=socket_handle()
say socket_connect(&host,{port},&mut h,5000)==SocketStatus.Ok
say socket_close(&mut h)==SocketStatus.Ok
say socket_connect(&host,{port},&mut h,5000)==SocketStatus.Ok
"""
        self.assertEqual(self.server(socket.AF_INET,"127.0.0.1",accept,program),[b"true"]*4)

    def test_failed_connection_owner_stays_closed(self):
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as reserved:
            reserved.bind(("127.0.0.1",0)) # no listen; avoids port reuse race
            port=reserved.getsockname()[1]
            source=f"""let host=bytes_from("127.0.0.1")
let h=socket_handle()
let s=socket_connect(&host,{port},&mut h,500)
say s==SocketStatus.ConnectError or s==SocketStatus.Timeout
say not socket_is_open(&h)
say socket_close(&mut h)==SocketStatus.Closed
"""
            self.assertEqual(self.run_source(source),[b"true"]*3)
