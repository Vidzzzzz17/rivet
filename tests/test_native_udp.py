"""Bounded, checked native UDP datagram exchange over actual loopback."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC = next((c for c in ("clang", "gcc", "cc") if shutil.which(c)), None)
INPUT = 'let host=bytes_from("127.0.0.1")\nlet request=bytes_from("ping")\nlet response=bytes_from("keep")\n'


class UdpChecks(unittest.TestCase):
    def test_explicit_borrow_and_type_rejections(self):
        for call in (
            "udp_exchange(&host,1,&request,&mut request,1,10)",
            "udp_exchange(&host,1,&request,&response,1,10)",
            "udp_exchange(&host,true,&request,&mut response,1,10)",
            "udp_exchange(&host,1,&request,&mut response,1,true)",
            "udp_exchange(&host,1,&request,&mut response,1)",
        ):
            with self.subTest(call=call), self.assertRaises(RivetError):
                emit_c(INPUT+call+"\n")
        with self.assertRaises(RivetError):
            emit_c("fn f(h:&bytes,r:&mut bytes):bool\nrequires udp_exchange(&h,1,&h,&mut r,1,1)==NetStatus.Ok\nreturn true\nend\n")
        with self.assertRaises(RivetError):
            emit_c("fn f(x:i64):i64\n"+INPUT+"udp_exchange(&host,1,&request,&mut response,1,10)\nreturn x\nend\nlet p=parallel_pair(f,1,f,2)\n")
        self.assertNotIn("#define RIVET_NET 1\n",emit_c("say 42\n"))
        self.assertIn("#define RIVET_NET 1\n",emit_c(INPUT+"udp_exchange(&host,1,&request,&mut response,1,10)\n"))


@unittest.skipUnless(CC,"C compiler required")
class UdpExecution(unittest.TestCase):
    def exchange(self, payload, limit, status="Ok", *, request=b"ping", family=socket.AF_INET, timeout=2500, rogue=False, sanitized=False):
        address="127.0.0.1" if family==socket.AF_INET else "::1"
        with socket.socket(family,socket.SOCK_DGRAM) as peer,tempfile.TemporaryDirectory() as folder:
            try:
                peer.bind((address,0))
            except OSError as exc:
                if family==socket.AF_INET6:
                    self.skipTest(f"IPv6 loopback unavailable: {exc}")
                raise
            peer.settimeout(5)
            port=peer.getsockname()[1]
            root=Path(folder)
            exe=root/("exchange.exe" if os.name=="nt" else "exchange")
            source=f'let host=bytes_from("{address}")\nlet request=buffer({len(request)})\n'
            source+="".join(f"request[{i}]=u8({v})\n" for i,v in enumerate(request))
            source+=f'''let response=bytes_from("keep")
say udp_exchange(&host,{port},&request,&mut response,{limit},{timeout})==NetStatus.{status}
say len(response)
for i in 0..len(response)
    say i64(response[i])
end
'''
            if sanitized:
                c=root/"program.c"
                c.write_text(emit_c(source),encoding="utf-8")
                flags=["-DRIVET_TRACK_HEAP","-fsanitize=undefined","-fno-sanitize-recover=all"]
                subprocess.run([CC,"-std=c11","-O2",*flags,str(c),"-o",str(exe)],check=True,timeout=40)
            else:
                build_native(source,exe,compiler=CC)
            received=[]
            errors=[]
            def serve():
                try:
                    data, remote=peer.recvfrom(65536)
                    received.append(data)
                    if rogue:
                        with socket.socket(family,socket.SOCK_DGRAM) as intruder:
                            intruder.bind((address,0))
                            intruder.sendto(b"wrong",remote)
                    if payload is not None:
                        peer.sendto(payload,remote)
                        # A second datagram must not be concatenated.
                        peer.sendto(b"ignored",remote)
                except Exception as exc:
                    errors.append(exc)
            service=threading.Thread(target=serve,daemon=True)
            service.start()
            result=subprocess.run([str(exe)],capture_output=True,timeout=10)
            service.join(6)
            self.assertFalse(service.is_alive())
            self.assertEqual(errors,[])
            self.assertEqual(received,[request])
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stderr,b"")
            expected=payload if status=="Ok" else b"keep"
            self.assertEqual(result.stdout.splitlines(),[b"true",str(len(expected)).encode(),*[str(x).encode() for x in expected]])

    def test_ipv4_binary_exact_limit_and_wrong_peer_ignored(self):
        self.exchange(b"\0\xffABC",5,rogue=True)

    def test_ipv6_compressed_loopback(self):
        self.exchange(b"hello",5,family=socket.AF_INET6)

    def test_empty_request_and_response(self):
        self.exchange(b"",0,request=b"")

    def test_oversized_datagram_preserves_output(self):
        self.exchange(b"abcdef",3,"TooLarge")
        self.exchange(b"x",0,"TooLarge")

    def test_deadline_preserves_output(self):
        self.exchange(None,16,"Timeout",timeout=250)

    def test_maximum_conservative_datagram_boundary(self):
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as peer,tempfile.TemporaryDirectory() as folder:
            # Darwin defaults to a small UDP send buffer. The independent
            # peer also needs room for a full-sized datagram.
            peer.setsockopt(socket.SOL_SOCKET,socket.SO_SNDBUF,131072)
            peer.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,131072)
            peer.bind(("127.0.0.1",0))
            peer.settimeout(5)
            port=peer.getsockname()[1]
            source=f"""let host=bytes_from("127.0.0.1")
let request=buffer(65507)
request[65506]=u8(42)
let response=bytes_from("keep")
say udp_exchange(&host,{port},&request,&mut response,65507,3000)==NetStatus.Ok
say len(response)
say i64(response[0])
say i64(response[65506])
"""
            exe=Path(folder)/("maximum.exe" if os.name=="nt" else "maximum")
            build_native(source,exe,compiler=CC)
            errors=[]
            def serve():
                try:
                    data,remote=peer.recvfrom(65536)
                    self.assertEqual(data,b"\0"*65506+bytes([42]))
                    peer.sendto(bytes([17])+b"\0"*65505+bytes([23]),remote)
                except Exception as exc:
                    errors.append(exc)
            thread=threading.Thread(target=serve,daemon=True)
            thread.start()
            result=subprocess.run([str(exe)],capture_output=True,timeout=8)
            thread.join(6)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors,[],f"peer error; client output: {result.stdout!r}, {result.stderr!r}")
            self.assertEqual((result.returncode,result.stdout.splitlines()),(0,[b"true",b"65507",b"17",b"23"]))

    def test_invalid_parameters_preserve_output(self):
        with tempfile.TemporaryDirectory() as folder:
            source=INPUT+'''let invalid=bytes_from("localhost")
let mapped=bytes_from("::ffff:127.0.0.1")
let huge=buffer(65508)
say udp_exchange(&invalid,1,&request,&mut response,1,1)==NetStatus.InvalidAddress
say udp_exchange(&mapped,1,&request,&mut response,1,1)==NetStatus.InvalidAddress
say udp_exchange(&host,0,&request,&mut response,1,1)==NetStatus.InvalidPort
say udp_exchange(&host,1,&huge,&mut response,1,1)==NetStatus.InvalidLimit
say udp_exchange(&host,1,&request,&mut response,65508,1)==NetStatus.InvalidLimit
say udp_exchange(&host,1,&request,&mut response,-1,1)==NetStatus.InvalidLimit
say udp_exchange(&host,1,&request,&mut response,1,0)==NetStatus.InvalidTimeout
say_utf8(&response)
'''
            exe=Path(folder)/("invalid.exe" if os.name=="nt" else "invalid")
            build_native(source,exe,compiler=CC)
            result=subprocess.run([str(exe)],capture_output=True,timeout=5)
            self.assertEqual((result.returncode,result.stdout.splitlines()),(0,[b"true"]*7+[b"keep"]))

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux socket-buffer regression test")
    def test_udp_room_grows_a_small_socket_without_global_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            c=root/"room.c"
            exe=root/"room"
            # Same emitted helper, exercised with intentionally small buffers
            # to emulate the constrained Darwin default on this Linux host.
            harness=r"""
#undef main
int main(void) {
    rv_socket s=socket(AF_INET,SOCK_DGRAM,IPPROTO_UDP);
    if (s==RV_BAD_SOCKET) return 1;
    int small_buffer=4096, current=0;
    rv_socklen length=sizeof(current);
    if(setsockopt(s,SOL_SOCKET,SO_SNDBUF,(const char*)&small_buffer,sizeof(small_buffer))!=0) return 2;
    if(setsockopt(s,SOL_SOCKET,SO_RCVBUF,(const char*)&small_buffer,sizeof(small_buffer))!=0) return 3;
    if(getsockopt(s,SOL_SOCKET,SO_SNDBUF,(char*)&current,&length)!=0 || current>=65507) return 4;
    if(!rv_udp_room(s,SO_SNDBUF,65507) || !rv_udp_room(s,SO_RCVBUF,65508)) return 5;
    if(getsockopt(s,SOL_SOCKET,SO_SNDBUF,(char*)&current,&length)!=0 || current<65507) return 6;
    if(getsockopt(s,SOL_SOCKET,SO_RCVBUF,(char*)&current,&length)!=0 || current<65508) return 7;
    RV_CLOSE_SOCKET(s);
    puts("bounded socket growth");
    return 0;
}
"""
            code=emit_c(INPUT+"udp_exchange(&host,1,&request,&mut response,1,1)\n")
            c.write_text("#define main rivet_unused_main\n"+code+harness,encoding="utf-8")
            subprocess.run([CC,"-std=c11","-O2","-fsanitize=undefined","-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=45)
            result=subprocess.run([str(exe)],capture_output=True,timeout=5)
            self.assertEqual((result.returncode,result.stdout.splitlines(),result.stderr),(0,[b"bounded socket growth"],b""))

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux native sanitizer check")
    def test_native_ubsan_and_heap_balance(self):
        self.exchange(b"123",3,sanitized=True)
        self.exchange(b"1234",3,"TooLarge",sanitized=True)
