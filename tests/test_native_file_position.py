"""Independent binary-read and 64-bit position fixtures for native streams."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
OPEN="""let path=bytes_from("input.bin")
let h=file_handle()
let position:i64=-7
let data=buffer(0)
say file_open_read(&path,&mut h)==HandleStatus.Ok
"""

class PositionChecks(unittest.TestCase):
    def test_ownership_effects_and_typed_output(self):
        for source in (
            "let h=file_handle()\nsay file_seek(&h,0)==FilePositionStatus.Ok\n",
            "let h=file_handle()\nlet p=0\nsay file_tell(&mut h,&p)==FilePositionStatus.Ok\n",
            "let h=file_handle()\nlet p=false\nsay file_tell(&mut h,&mut p)==FilePositionStatus.Ok\n",
            "let h=file_handle()\nlet m=move(h)\nsay file_seek(&mut h,0)==FilePositionStatus.Ok\n",
            "fn f(h:&mut FileHandle):i64\nrequires file_seek(&mut h,0)==FilePositionStatus.Ok\nreturn 1\nend\n",
            "fn f(h:&mut FileHandle,p:&mut i64):i64\nrequires file_tell(&mut h,&mut p)==FilePositionStatus.Ok\nreturn 1\nend\n",
        ):
            with self.subTest(source=source),self.assertRaises(RivetError):
                emit_c(source)

    def test_status_type_and_feature_gate(self):
        cases=("Ok","Closed","WrongMode","InvalidOffset","IoError")
        emit_c("match FilePositionStatus.Closed\n"+"".join("case FilePositionStatus."+x+"\nsay 1\n" for x in cases)+"end\n")
        self.assertNotIn("#define RIVET_FILE_POSITION 1",emit_c("say 42\n"))
        self.assertIn("#define RIVET_FILE_POSITION 1",emit_c(OPEN+"say file_tell(&mut h,&mut position)==FilePositionStatus.Ok\n"))
        emit_c("fn identity[T](s:T):T=s\nlet status=identity[FilePositionStatus](FilePositionStatus.Ok)\nsay status==FilePositionStatus.Ok\n")

@unittest.skipUnless(CC,"C compiler required")
class PositionExecution(unittest.TestCase):
    def execute(self,root,source,track=False):
        exe=root/("position.exe" if os.name=="nt" else "position")
        if track:
            c=root/"position.c"
            c.write_text(emit_c(source),encoding="utf-8")
            flags=["-fsanitize=undefined","-fno-sanitize-recover=all"] if sys.platform.startswith("linux") else []
            subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP",*flags,str(c),"-o",str(exe)],check=True,timeout=30)
        else:
            build_native(source,exe,compiler=CC)
        result=subprocess.run([str(exe)],cwd=root,capture_output=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stderr,b"")
        return result.stdout.splitlines()

    def test_random_access_with_buffering_and_eof_recovery(self):
        source=OPEN+"""say file_tell(&mut h,&mut position)==FilePositionStatus.Ok
say position
say file_read(&mut h,&mut data,3)==HandleStatus.Ok
say data[0]
say data[2]
say file_tell(&mut h,&mut position)==FilePositionStatus.Ok
say position
say file_seek(&mut h,5)==FilePositionStatus.Ok
say file_read(&mut h,&mut data,99)==HandleStatus.Ok
say data[0]
say data[2]
say file_read(&mut h,&mut data,1)==HandleStatus.Eof
say file_tell(&mut h,&mut position)==FilePositionStatus.Ok
say position
say file_seek(&mut h,1)==FilePositionStatus.Ok
say file_read(&mut h,&mut data,2)==HandleStatus.Ok
say data[0]
say data[1]
say file_tell(&mut h,&mut position)==FilePositionStatus.Ok
say position
say file_close(&mut h)==HandleStatus.Ok
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            original=bytes([0,255,17,91,40,66,19,7])
            (root/"input.bin").write_bytes(original)
            out=self.execute(root,source,track=True)
            self.assertEqual((root/"input.bin").read_bytes(),original)
        self.assertEqual(out,"true true 0 true 0 17 true 3 true true 66 7 true true 8 true true 255 17 true 3 true".encode().split())

    def test_large_position_does_not_extend_file(self):
        source=OPEN+"""say file_seek(&mut h,4294967313)==FilePositionStatus.Ok
say file_tell(&mut h,&mut position)==FilePositionStatus.Ok
say position
say file_read(&mut h,&mut data,1)==HandleStatus.Eof
say len(data)
say file_seek(&mut h,0)==FilePositionStatus.Ok
say file_read(&mut h,&mut data,1)==HandleStatus.Ok
say data[0]
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"input.bin").write_bytes(b"X")
            out=self.execute(root,source)
            self.assertEqual((root/"input.bin").read_bytes(),b"X")
        self.assertEqual(out,b"true true true 4294967313 true 0 true true 88".split())

    def test_negative_closed_and_write_mode_preserve_output(self):
        source="""let path=bytes_from("input.bin")
let output=bytes_from("output.bin")
let h=file_handle()
let position:i64=73
say file_tell(&mut h,&mut position)==FilePositionStatus.Closed
say position
say file_seek(&mut h,1)==FilePositionStatus.Closed
say file_open_read(&path,&mut h)==HandleStatus.Ok
say file_seek(&mut h,2)==FilePositionStatus.Ok
say file_seek(&mut h,-1)==FilePositionStatus.InvalidOffset
say file_tell(&mut h,&mut position)==FilePositionStatus.Ok
say position
say file_close(&mut h)==HandleStatus.Ok
say file_open_write_new(&output,&mut h)==HandleStatus.Ok
say file_seek(&mut h,0)==FilePositionStatus.WrongMode
say file_tell(&mut h,&mut position)==FilePositionStatus.WrongMode
say position
say file_close(&mut h)==HandleStatus.Ok
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"input.bin").write_bytes(b"abc")
            out=self.execute(root,source)
            self.assertEqual((root/"output.bin").read_bytes(),b"")
        self.assertEqual(out,b"true 73 true true true true true 2 true true true true 2 true".split())

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux sparse file fixture")
    def test_actual_sparse_file_read_above_4gib(self):
        source=OPEN+"""say file_seek(&mut h,4294967313)==FilePositionStatus.Ok
say file_read(&mut h,&mut data,2)==HandleStatus.Ok
say data[0]
say data[1]
say file_tell(&mut h,&mut position)==FilePositionStatus.Ok
say position
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with (root/"input.bin").open("wb") as stream:
                stream.seek(4294967313)
                stream.write(bytes([201,255]))
            out=self.execute(root,source)
        self.assertEqual(out,b"true true true 201 255 true 4294967315".split())

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux directory stream error fixture")
    def test_existing_read_error_not_silently_cleared(self):
        source=OPEN+"""say file_read(&mut h,&mut data,1)==HandleStatus.ReadError
say file_seek(&mut h,0)==FilePositionStatus.IoError
say file_tell(&mut h,&mut position)==FilePositionStatus.IoError
say position
say file_close(&mut h)==HandleStatus.Ok
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"input.bin").mkdir()
            out=self.execute(root,source)
        self.assertEqual(out,b"true true true true -7 true".split())
