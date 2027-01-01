"""Persistent listener ownership and actual accepted TCP streams."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import emit_c

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)


class ListenerChecks(unittest.TestCase):
    def test_unique_ownership_and_effects(self):
        for source in (
            "let h=listener_handle()\nlet copy=h\n",
            "let h=listener_handle()\nlet moved=move(h)\nsay listener_port(&h)\n",
            "let h=listener_handle()\nlet moved=move(h)\nlet again=move(h)\n",
            "let h=listener_handle()\nsay listener_close(&h)==ListenerStatus.Ok\n",
            "let v:Vec[ListenerHandle]=vec()\n",
            "struct Box\nfield h:ListenerHandle\nend\n",
            "enum E\nSome(ListenerHandle)\nNone\nend\n",
            "fn f[T:Scalar](x:T):T=x\nlet h=listener_handle()\nlet a=f[ListenerHandle](move(h))\n",
            "fn f(h:&mut ListenerHandle):i64\nrequires listener_close(&mut h)==ListenerStatus.Ok\nreturn 0\nend\n",
            "fn worker(x:i64):i64\nlet h=listener_handle()\nreturn x\nend\nsay parallel_pair(worker,1,worker,2)[0]\n",
            "fn handler(req:&bytes,reply:&mut bytes):bool\nlet h=listener_handle()\nreturn true\nend\nlet host=bytes_from(\"127.0.0.1\")\nsay tcp_serve(&host,80,handler,1,1,1,100)==ServerStatus.Ok\n",
            "let h=listener_handle()\nlet conn=socket_handle()\nsay listener_accept(&h,&mut conn,100)==ListenerStatus.Ok\n",
            "let h=listener_handle()\nlet conn=socket_handle()\nsay listener_accept(&mut h,&conn,100)==ListenerStatus.Ok\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)

    def test_exhaustive_and_readonly_contract(self):
        variants=("Ok","Closed","AlreadyOpen","TargetOpen","InvalidAddress","InvalidPort",
                  "InvalidBacklog","InvalidTimeout","SocketError","BindError","ListenError",
                  "AcceptError","Timeout","CloseError")
        emit_c("match ListenerStatus.Closed\n"+"".join("case ListenerStatus."+x+"\nsay 1\n" for x in variants)+"end\n")
        emit_c("fn f(h:&ListenerHandle):i64\nrequires listener_is_open(&h)\nreturn listener_port(&h)\nend\n")


@unittest.skipUnless(CC,"C compiler required")
class ListenerExecution(unittest.TestCase):
    def run_source(self,source):
        with tempfile.TemporaryDirectory() as tmp:
            c=Path(tmp)/"client.c"
            exe=Path(tmp)/("test.exe" if os.name=="nt" else "test")
            c.write_text(emit_c(source),encoding="utf-8")
            flags=["-lws2_32"] if os.name=="nt" else []
            if os.name!="nt" and os.uname().sysname=="Linux":
                flags += ["-fsanitize=undefined","-fno-sanitize-recover=all"]
            subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP",str(c),"-o",str(exe),*flags],check=True,timeout=40)
            p=subprocess.run([str(exe)],capture_output=True,timeout=20)
            self.assertEqual((p.returncode,p.stderr),(0,b""))
            return p.stdout.splitlines()

    def true_lines(self,source,count):
        self.assertEqual(self.run_source(source),[b"true"]*count)

    def test_closed_invalid_ephemeral_and_bind_collision(self):
        self.true_lines("""let host=bytes_from("127.0.0.1")
let bad=bytes_from("localhost")
let mapped=bytes_from("::ffff:127.0.0.1")
let h=listener_handle()
let other=listener_handle()
let conn=socket_handle()
say not listener_is_open(&h)
say listener_port(&h)==0
say listener_close(&mut h)==ListenerStatus.Closed
say listener_accept(&mut h,&mut conn,100)==ListenerStatus.Closed
say listener_open(&bad,0,&mut h,1)==ListenerStatus.InvalidAddress
say listener_open(&mapped,0,&mut h,1)==ListenerStatus.InvalidAddress
say listener_open(&host,-1,&mut h,1)==ListenerStatus.InvalidPort
say listener_open(&host,65536,&mut h,1)==ListenerStatus.InvalidPort
say listener_open(&host,0,&mut h,0)==ListenerStatus.InvalidBacklog
say listener_open(&host,0,&mut h,129)==ListenerStatus.InvalidBacklog
say listener_open(&host,0,&mut h,4)==ListenerStatus.Ok
say listener_port(&h)>0
say listener_open(&host,0,&mut h,1)==ListenerStatus.AlreadyOpen
let port=listener_port(&h)
say listener_open(&host,port,&mut other,1)==ListenerStatus.BindError
say not listener_is_open(&other)
say listener_port(&other)==0
say listener_accept(&mut h,&mut conn,0)==ListenerStatus.InvalidTimeout
say listener_accept(&mut h,&mut conn,50)==ListenerStatus.Timeout
say not socket_is_open(&conn)
say listener_is_open(&h)
say listener_close(&mut h)==ListenerStatus.Ok
say listener_port(&h)==0
say listener_open(&host,port,&mut other,1)==ListenerStatus.Ok
""",23)

    def exchange(self,host):
        self.true_lines(f"""fn own[T](v:T):T=move(v)
fn alias(h:&mut ListenerHandle):&mut ListenerHandle from h
return &mut h
end
let host=bytes_from("{host}")
let h=listener_handle()
say listener_open(&host,0,&mut h,4)==ListenerStatus.Ok
let port=listener_port(&h)
let listener=own[ListenerHandle](move(h))
let client1=socket_handle()
let client2=socket_handle()
let peer1=socket_handle()
let peer2=socket_handle()
say socket_connect(&host,port,&mut client1,5000)==SocketStatus.Ok
say listener_accept(&mut listener,&mut peer1,5000)==ListenerStatus.Ok
say socket_connect(&host,port,&mut client2,5000)==SocketStatus.Ok
say listener_accept(&mut listener,&mut peer1,100)==ListenerStatus.TargetOpen
if true
let borrowed=alias(&mut listener)
say listener_accept(&mut borrowed,&mut peer2,5000)==ListenerStatus.Ok
end
say listener_close(&mut listener)==ListenerStatus.Ok
say not listener_is_open(&listener)
let a=bytes_from("a")
let b=bytes_from("b")
let out=buffer(0)
say socket_send(&mut client1,&a,5000)==SocketStatus.Ok
say socket_send(&mut client2,&b,5000)==SocketStatus.Ok
say socket_read(&mut peer1,&mut out,1,5000)==SocketStatus.Ok
say out[0]==u8(97)
say socket_read(&mut peer2,&mut out,1,5000)==SocketStatus.Ok
say out[0]==u8(98)
say socket_send(&mut peer1,&b,5000)==SocketStatus.Ok
say socket_send(&mut peer2,&a,5000)==SocketStatus.Ok
say socket_read(&mut client1,&mut out,1,5000)==SocketStatus.Ok
say out[0]==u8(98)
say socket_read(&mut client2,&mut out,1,5000)==SocketStatus.Ok
say out[0]==u8(97)
say socket_shutdown_write(&mut peer1)==SocketStatus.Ok
say socket_read(&mut client1,&mut out,1,5000)==SocketStatus.Eof
say len(out)==0
say socket_close(&mut client1)==SocketStatus.Ok
say socket_close(&mut peer1)==SocketStatus.Ok
""",25)

    def test_actual_ipv4_two_connections_survive_listener_close(self):
        self.exchange("127.0.0.1")

    def test_actual_ipv6_two_connections_survive_listener_close(self):
        try:
            with socket.socket(socket.AF_INET6,socket.SOCK_STREAM) as probe:
                probe.bind(("::1",0))
        except OSError as e:
            self.skipTest(f"IPv6 loopback unavailable: {e}")
        self.exchange("::1")

    def test_lexical_drop_break_continue_return_and_reopen(self):
        self.true_lines("""fn make(host:&bytes):ListenerHandle
let l=listener_handle()
let status=listener_open(&host,0,&mut l,1)
return move(l)
end
let host=bytes_from("127.0.0.1")
let outer=make(&host)
say listener_is_open(&outer)
let port=listener_port(&outer)
say listener_close(&mut outer)==ListenerStatus.Ok
for i in 0..3
let h=listener_handle()
say listener_open(&host,port,&mut h,1)==ListenerStatus.Ok
if i==0
continue
end
if i==1
break
end
end
say listener_open(&host,port,&mut outer,1)==ListenerStatus.Ok
""",5)
