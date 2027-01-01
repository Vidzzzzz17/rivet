"""Explicit native hostname resolution, without Internet-dependent tests."""
import ipaddress
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c, emit_library

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
BASE="""let name=bytes_from("localhost")
let out=bytes_from("unchanged")
"""

class ResolveChecks(unittest.TestCase):
    def test_borrow_type_and_effect_rejections(self):
        for statement in (
            "say resolve_host(name,4,&mut out)==ResolveStatus.Ok",
            "say resolve_host(&mut name,4,&mut out)==ResolveStatus.Ok",
            "say resolve_host(&name,4,&out)==ResolveStatus.Ok",
            "say resolve_host(&name,true,&mut out)==ResolveStatus.Ok",
            "say resolve_host(&name,4,&mut name)==ResolveStatus.Ok",
            "say resolve_host(&name,resize(&mut name,1),&mut out)==ResolveStatus.Ok",
            "say resolve_host(&name,4)==ResolveStatus.Ok",
        ):
            with self.subTest(statement=statement),self.assertRaises(RivetError):
                emit_c(BASE+statement+"\n")
        for source in (
            "fn f(name:&bytes,out:&mut bytes):i64\nrequires resolve_host(&name,4,&mut out)==ResolveStatus.Ok\nreturn 1\nend\n",
            "fn f(x:i64):i64\nlet name=bytes_from(\"localhost\")\nlet out=buffer(0)\nreturn i64(resolve_host(&name,4,&mut out)==ResolveStatus.Ok)\nend\nsay parallel_pair(f,1,f,2)[0]\n",
            "fn handler(req:&bytes,reply:&mut bytes):bool=resolve_host(&req,4,&mut reply)==ResolveStatus.Ok\nlet ip=bytes_from(\"127.0.0.1\")\nsay tcp_serve(&ip,80,handler,1,1,1,100)==ServerStatus.Ok\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)
        with self.assertRaises(RivetError):
            emit_library("fn f(x:i64):i64\nlet name=bytes_from(\"localhost\")\nlet out=buffer(0)\nlet status=resolve_host(&name,4,&mut out)\nreturn x\nend\n",["f"])

    def test_resolve_status_exhaustiveness_and_generics(self):
        names=("Ok","InvalidName","InvalidFamily","NotFound","TemporaryFailure","NoUsableAddress","ResolverError")
        emit_c("match ResolveStatus.Ok\n"+"".join("case ResolveStatus."+n+"\nsay 1\n" for n in names)+"end\n")
        with self.assertRaises(RivetError):
            emit_c("match ResolveStatus.Ok\ncase ResolveStatus.Ok\nsay 1\nend\n")
        emit_c("fn identity[T](x:T):T=x\nlet status=identity[ResolveStatus](ResolveStatus.Ok)\nsay status==ResolveStatus.Ok\n")

@unittest.skipUnless(CC,"C compiler required")
class ResolveExecution(unittest.TestCase):
    def run_source(self,source,tracked=True,modify=None,root=None):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);c=p/"resolve.c";exe=p/("resolve.exe" if os.name=="nt" else "resolve")
            filename=str(root/"main.rvt") if root else "<native>"
            if tracked or modify:
                out=emit_c(source,filename=filename,module_root=root)
                c.write_text(modify(out) if modify else out,encoding="utf-8")
                flags=["-lws2_32"] if os.name=="nt" else []
                if os.name!="nt" and os.uname().sysname=="Linux":
                    flags+=["-fsanitize=undefined","-fno-sanitize-recover=all"]
                subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP",str(c),"-o",str(exe),*flags],check=True,timeout=45)
            else:
                build_native(source,exe,compiler=CC,filename=filename,module_root=root)
            r=subprocess.run([str(exe)],capture_output=True,timeout=20)
            self.assertEqual((r.returncode,r.stderr),(0,b""),r)
            return r.stdout.splitlines()

    def test_invalid_names_and_family_never_enter_resolver(self):
        names=["","127.0.0.1","::1","https://localhost","localhost:80"," local","local host",
               ".localhost","a..b","-abc","abc-","a-.b","a.-b","_"+"abc","a"*64,
               ".".join(["a"*63]*4),"a/b","a@b","a%20b"]
        src="let out=bytes_from(\"unchanged\")\n"
        for i,name in enumerate(names):
            src+=f'let h{i}=bytes_from("{name}")\nsay resolve_host(&h{i},4,&mut out)==ResolveStatus.InvalidName\n'
        src+=BASE.replace('let out=bytes_from("unchanged")\n','')+"""say resolve_host(&name,5,&mut out)==ResolveStatus.InvalidFamily
say resolve_host(&name,-1,&mut out)==ResolveStatus.InvalidFamily
let hidden=bytes_from("localhost")
hidden[4]=u8(0)
say resolve_host(&hidden,4,&mut out)==ResolveStatus.InvalidName
hidden[4]=u8(255)
say resolve_host(&hidden,4,&mut out)==ResolveStatus.InvalidName
say_utf8(&out)
"""
        # A resolver call on invalid input is itself a test failure.
        def forbid(c):
            self.assertIn("int result=getaddrinfo(name,NULL,&hints,&results);",c)
            return c.replace("int result=getaddrinfo(name,NULL,&hints,&results);","int result=0; abort();")
        self.assertEqual(self.run_source(src,modify=forbid),[b"true"]*(len(names)+4)+[b"unchanged"])

    def test_real_localhost_v4_v6_and_any(self):
        for family,af in ((4,socket.AF_INET),(6,socket.AF_INET6),(0,socket.AF_UNSPEC)):
            try:
                actual={ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo("localhost",None,af,socket.SOCK_STREAM)
                        if x[0] in (socket.AF_INET,socket.AF_INET6)}
            except socket.gaierror:
                actual=set()
            src=BASE+f"""let status=resolve_host(&name,{family},&mut out)
say status==ResolveStatus.Ok
say_utf8(&out)
"""
            result=self.run_source(src)
            if actual:
                self.assertEqual(result[0],b"true")
                addr=ipaddress.ip_address(result[1].decode())
                self.assertIn(addr,actual)
                self.assertTrue(addr.is_loopback)
                if family:self.assertEqual(addr.version,family)
            else:
                self.assertEqual(result,[b"false",b"unchanged"])

    def test_deterministic_system_failure_statuses_preserve_output(self):
        for code,status in (("EAI_NONAME","NotFound"),("EAI_AGAIN","TemporaryFailure"),
                            ("EAI_FAIL","ResolverError"),("0","NoUsableAddress")):
            source=BASE+f"say resolve_host(&name,4,&mut out)==ResolveStatus.{status}\nsay_utf8(&out)\n"
            def substitute(c):
                original="int result=getaddrinfo(name,NULL,&hints,&results);"
                self.assertIn(original,c)
                return c.replace(original,"int result="+code+";")
            with self.subTest(code=code):
                self.assertEqual(self.run_source(source,modify=substitute),[b"true",b"unchanged"])

    def test_bounded_candidates_skip_mapped_and_scoped_ipv6(self):
        # Injectable system result only for this unit test; real resolver
        # integration is independently tested on localhost.
        for count,expected in ((3,b"::1"),(65,b"unchanged")):
            src=BASE+f"say resolve_host(&name,6,&mut out)==ResolveStatus.{('Ok' if count==3 else 'NoUsableAddress')}\nsay_utf8(&out)\n"
            def substitute(c):
                original="int result=getaddrinfo(name,NULL,&hints,&results);"
                self.assertIn(original,c)
                fixture=f"""
    struct addrinfo list[{count}]={{0}};
    struct sockaddr_in6 scoped={{0}}, mapped={{0}}, clean={{0}};
    scoped.sin6_scope_id=5;
    uint8_t mapped_bytes[16]={{0,0,0,0,0,0,0,0,0,0,255,255,127,0,0,1}};
    memcpy(&mapped.sin6_addr,mapped_bytes,16);
    uint8_t clean_bytes[16]={{0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1}};
    memcpy(&clean.sin6_addr,clean_bytes,16);
    for (int i=0;i<{count};++i) {{
        list[i].ai_family=AF_INET6;
        list[i].ai_addrlen=sizeof(struct sockaddr_in6);
        list[i].ai_addr=(struct sockaddr *)(i==0 ? &mapped : i=={count}-1 ? &clean : &scoped);
        list[i].ai_next=i=={count}-1 ? NULL : &list[i+1];
    }}
    results=list;
    int result=0;
"""
                return c.replace(original,fixture).replace("if (results) freeaddrinfo(results);","/* test-owned fixture */")
            with self.subTest(count=count):
                self.assertEqual(self.run_source(src,modify=substitute),[b"true",expected])

    def test_repeated_resolution_and_real_tcp_connection(self):
        # Actual OS resolver output feeds the existing strict numeric socket
        # API, with no network access beyond our own ephemeral loopback server.
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as server:
            server.bind(("127.0.0.1",0));server.listen(1);server.settimeout(15)
            errors=[]
            def peer():
                try:
                    with server.accept()[0] as client:
                        client.settimeout(5)
                        received=b""
                        while len(received)<5:
                            part=client.recv(5-len(received))
                            if not part: break
                            received+=part
                        self.assertEqual(received,b"hello")
                        client.sendall(b"world")
                except BaseException as e: errors.append(e)
            t=threading.Thread(target=peer,daemon=True);t.start()
            src=BASE+f"""for n in 0..25
say resolve_host(&name,4,&mut out)==ResolveStatus.Ok
end
let s=socket_handle()
say socket_connect(&out,{server.getsockname()[1]},&mut s,5000)==SocketStatus.Ok
let request=bytes_from("hello")
say socket_send(&mut s,&request,5000)==SocketStatus.Ok
let reply=buffer(0)
let all=buffer(0)
while len(all)<5
let status=socket_read(&mut s,&mut reply,5,5000)
if status!=SocketStatus.Ok
break
end
let n=append_bytes(&mut all,&reply)
end
say_utf8(&all)
say socket_close(&mut s)==SocketStatus.Ok
"""
            result=self.run_source(src)
            t.join(16);self.assertFalse(t.is_alive())
            if errors:raise errors[0]
            self.assertEqual(result,[b"true"]*27+[b"world",b"true"])

    def test_module_generic_status_and_owned_output(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"resolver.rvt").write_text("""fn resolve(name:&bytes,out:&mut bytes):ResolveStatus
return resolve_host(&name,4,&mut out)
end
fn same[T](x:T):T=x
""",encoding="utf-8")
            src='import "resolver.rvt" as resolver\n'+BASE+"""let status=resolver.resolve(&name,&mut out)
say resolver.same[ResolveStatus](status)==ResolveStatus.Ok
say_utf8(&out)
"""
            result=self.run_source(src,root=root)
            self.assertEqual(result[0],b"true")
            self.assertTrue(ipaddress.ip_address(result[1].decode()).is_loopback)
