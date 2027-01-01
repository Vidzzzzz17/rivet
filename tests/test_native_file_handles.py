"""Persistent native stream ownership, checked statuses and automatic cleanup."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native,emit_c

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)

class FileHandleChecks(unittest.TestCase):
    def test_cannot_copy_move_twice_or_mutate_shared_handle(self):
        for source in (
            "let h=file_handle()\nlet copy=h\n",
            "let h=file_handle()\nlet moved=move(h)\nsay file_is_open(&h)\n",
            "let h=file_handle()\nlet moved=move(h)\nlet again=move(h)\n",
            "let h=file_handle()\nsay file_close(&h)==HandleStatus.Ok\n",
            "fn close(h:&FileHandle):bool=file_close(&mut h)==HandleStatus.Ok\n",
            "fn consume(h:&mut FileHandle):FileHandle=move(h)\n",
            "fn bad(h:&mut FileHandle):i64=len(h)\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)

    def test_cannot_store_standalone_handles_in_data(self):
        for source in (
            "let v:Vec[FileHandle]=vec()\n",
            "struct Box\nfield handle:FileHandle\nend\n",
            "enum Maybe\nSome(FileHandle)\nAbsent\nend\n",
            "struct Box[T]\nfield data:T\nend\nlet h=file_handle()\nlet b=Box[FileHandle](move(h))\n",
            "fn id[T:Scalar](x:T):T=x\nlet h=file_handle()\nlet b=id[FileHandle](move(h))\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)

    def test_effects_remain_restricted(self):
        for source in (
            "fn f(h:&mut FileHandle):i64\nrequires file_close(&mut h)==HandleStatus.Ok\nreturn 1\nend\n",
            "fn worker(x:i64):i64\nlet h=file_handle()\nreturn x\nend\nsay parallel_pair(worker,1,worker,2)[0]\n",
            "fn handler(request:&bytes,reply:&mut bytes):bool\nlet h=file_handle()\nreturn true\nend\nlet host=bytes_from(\"127.0.0.1\")\nsay tcp_serve(&host,80,handler,1,1,1,100)==ServerStatus.Ok\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)

    def test_handle_status_exhaustive_and_open_predicate_contract(self):
        src="fn f(h:&FileHandle):i64\nrequires file_is_open(&h)\nreturn 1\nend\n"
        emit_c(src)
        variants=("Ok","Closed","AlreadyOpen","InvalidPath","OpenError","InvalidLimit",
                  "WrongMode","ReadError","WriteError","CloseError","Eof")
        emit_c("match HandleStatus.Closed\n"+"".join("case HandleStatus."+x+"\nsay 1\n" for x in variants)+"end\n")

@unittest.skipUnless(CC,"C compiler required")
class FileHandleExecution(unittest.TestCase):
    def run_source(self,source,root,tracked=False):
        exe=root/("test.exe" if os.name=="nt" else "test")
        if tracked:
            c=root/"test.c"
            c.write_text(emit_c(source),encoding="utf-8")
            subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP",str(c),"-o",str(exe)],check=True,timeout=30)
        else:
            build_native(source,exe,compiler=CC)
        result=subprocess.run([str(exe)],cwd=root,capture_output=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stderr,b"")
        return result.stdout.splitlines()

    def test_binary_chunked_read_write_flush_eof_and_reopen(self):
        source="""let path=bytes_from("sample.bin")
let h=file_handle()
say not file_is_open(&h)
say file_open_write_new(&path,&mut h)==HandleStatus.Ok
say file_is_open(&h)
let a=buffer(2)
a[0]=u8(0)
a[1]=u8(255)
let b=bytes_from("x")
say file_write(&mut h,&a)==HandleStatus.Ok
say file_write(&mut h,&b)==HandleStatus.Ok
say file_flush(&mut h)==HandleStatus.Ok
say file_close(&mut h)==HandleStatus.Ok
say file_open_read(&path,&mut h)==HandleStatus.Ok
let output=bytes_from("old")
say file_read(&mut h,&mut output,2)==HandleStatus.Ok
say len(output)
say output[0]
say output[1]
say file_read(&mut h,&mut output,10)==HandleStatus.Ok
say_utf8(&output)
say file_read(&mut h,&mut output,10)==HandleStatus.Eof
say len(output)
say file_read(&mut h,&mut output,10)==HandleStatus.Eof
say file_close(&mut h)==HandleStatus.Ok
say file_close(&mut h)==HandleStatus.Closed
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            output=self.run_source(source,root)
            self.assertEqual((root/"sample.bin").read_bytes(),bytes([0,255,120]))
        self.assertEqual(output,[b"true"]*9+[b"2",b"0",b"255",b"true",b"x",b"true",b"0"]+[b"true"]*3)

    def test_wrong_mode_invalid_limit_existing_path_and_preservation(self):
        src="""let path=bytes_from("old.bin")
let missing=bytes_from("missing.bin")
let invalid=buffer(1)
let h=file_handle()
let output=bytes_from("preserve")
say file_read(&mut h,&mut output,5)==HandleStatus.Closed
say file_open_read(&invalid,&mut h)==HandleStatus.InvalidPath
say file_open_read(&missing,&mut h)==HandleStatus.OpenError
say file_open_write_new(&path,&mut h)==HandleStatus.OpenError
say not file_is_open(&h)
say file_open_read(&path,&mut h)==HandleStatus.Ok
say file_open_read(&missing,&mut h)==HandleStatus.AlreadyOpen
say file_read(&mut h,&mut output,0)==HandleStatus.InvalidLimit
say file_read(&mut h,&mut output,16777217)==HandleStatus.InvalidLimit
say file_write(&mut h,&output)==HandleStatus.WrongMode
say file_flush(&mut h)==HandleStatus.WrongMode
say_utf8(&output)
say file_read(&mut h,&mut output,1)==HandleStatus.Ok
say_utf8(&output)
say file_close(&mut h)==HandleStatus.Ok
let new_path=bytes_from("new.bin")
say file_open_write_new(&new_path,&mut h)==HandleStatus.Ok
say file_read(&mut h,&mut output,1)==HandleStatus.WrongMode
say_utf8(&output)
say file_close(&mut h)==HandleStatus.Ok
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"old.bin").write_bytes(b"original")
            output=self.run_source(src,root,tracked=True)
            self.assertEqual((root/"old.bin").read_bytes(),b"original")
            self.assertEqual((root/"new.bin").read_bytes(),b"")
            self.assertFalse((root/"missing.bin").exists())
        self.assertEqual(output,[b"true"]*11+[b"preserve",b"true",b"o",b"true",b"true",b"true",b"o",b"true"])

    def test_move_return_and_scope_drop_balanced(self):
        src="""fn open(path:&bytes):FileHandle
let h=file_handle()
file_open_read(&path,&mut h)
return move(h)
end
fn identity[T](x:T):T = move(x)
fn consume(h:FileHandle):bool = file_is_open(&h)
let path=bytes_from("sample.bin")
let h=open(&path)
let moved=identity[FileHandle](move(h))
let data=buffer(0)
say file_read(&mut moved,&mut data,5)==HandleStatus.Ok
say_utf8(&data)
say consume(move(moved))
if true
    let another=open(&path)
    say file_is_open(&another)
end
for i in 0..3
    let loop_file=open(&path)
    if i==0
        continue
    end
    break
end
let unopened=file_handle()
let final_empty=move(unopened)
say not file_is_open(&final_empty)
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"sample.bin").write_bytes(b"hello worlds")
            output=self.run_source(src,root,tracked=True)
        self.assertEqual(output,[b"true",b"hello",b"true",b"true",b"true"])

    def test_mutable_borrow_return_and_reopen_empty_file(self):
        src="""fn alias(h:&mut FileHandle):&mut FileHandle from h
return &mut h
end
let h=file_handle()
let path=bytes_from("empty.bin")
let output=bytes_from("old")
if true
    let ref=alias(&mut h)
    say file_open_read(&path,&mut ref)==HandleStatus.Ok
    say file_read(&mut ref,&mut output,1)==HandleStatus.Eof
    say len(output)
    say file_close(&mut ref)==HandleStatus.Ok
end
say not file_is_open(&h)
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"empty.bin").write_bytes(b"")
            output=self.run_source(src,root,tracked=True)
        self.assertEqual(output,[b"true",b"true",b"0",b"true",b"true"])

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux directory read error")
    def test_real_read_error_preserves_previous_output(self):
        src="""let path=bytes_from("folder")
let h=file_handle()
let output=bytes_from("preserve")
let status=file_open_read(&path,&mut h)
if status==HandleStatus.Ok
    say file_read(&mut h,&mut output,8)==HandleStatus.ReadError
    say file_close(&mut h)==HandleStatus.Ok
else
    say status==HandleStatus.OpenError
    say not file_is_open(&h)
end
say_utf8(&output)
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"folder").mkdir()
            output=self.run_source(src,root,tracked=True)
        self.assertEqual(output,[b"true",b"true",b"preserve"])

    def test_automatic_close_flushes_new_file(self):
        src="""let path=bytes_from("created.bin")
if true
    let h=file_handle()
    say file_open_write_new(&path,&mut h)==HandleStatus.Ok
    let data=bytes_from("buffered")
    say file_write(&mut h,&data)==HandleStatus.Ok
end
let read_handle=file_handle()
say file_open_read(&path,&mut read_handle)==HandleStatus.Ok
let read_data=buffer(0)
say file_read(&mut read_handle,&mut read_data,64)==HandleStatus.Ok
say_utf8(&read_data)
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            output=self.run_source(src,root,tracked=True)
            self.assertEqual((root/"created.bin").read_bytes(),b"buffered")
        self.assertEqual(output,[b"true",b"true",b"true",b"true",b"buffered"])

if __name__=="__main__":
    unittest.main()
