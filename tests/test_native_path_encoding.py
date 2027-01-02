"""Real native filesystem interoperability with platform-appropriate path bytes."""
import errno
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from rivet.native import build_native, emit_c

CC = next((x for x in ("clang", "gcc", "cc") if shutil.which(x)), None)
ROUNDTRIP = '''let parent=bytes_from("資料🌍")
let names=buffer(0)
say dir_list(&parent,&mut names,128)==DirStatus.Ok
let name=slice_bytes(&names,0,len(names)-1)
let slash=bytes_from("/")
append_bytes(&mut parent,&slash)
append_bytes(&mut parent,&name)
let size=-1
say path_info(&parent,&mut size)==PathStatus.RegularFile
say size
let data=bytes_from("previous")
say try_read_file(&parent,&mut data,2)==FileStatus.TooLarge
say_utf8(&data)
say try_read_file(&parent,&mut data,8)==FileStatus.Ok
say_utf8(&data)
let direct=read_file(&parent,8)
say_utf8(&direct)
let h=file_handle()
say file_open_read(&parent,&mut h)==HandleStatus.Ok
say file_read(&mut h,&mut data,8)==HandleStatus.Ok
say_utf8(&data)
say file_close(&mut h)==HandleStatus.Ok
let dst=bytes_from("資料🌍/コピー😀")
say copy_file_new(&parent,&dst,8)==FileStatus.Ok
let changed=bytes_from("changed")
say try_write_file_new(&dst,&changed)==FileStatus.OutputCreate
say file_open_write_new(&dst,&mut h)==HandleStatus.OpenError
let dst2=bytes_from("資料🌍/写✍")
say write_file_new(&dst2,&data)
let dst3=bytes_from("資料🌍/新")
say try_write_file_new(&dst3,&data)==FileStatus.Ok
let dst4=bytes_from("資料🌍/保存")
say file_open_write_new(&dst4,&mut h)==HandleStatus.Ok
say file_write(&mut h,&data)==HandleStatus.Ok
say file_close(&mut h)==HandleStatus.Ok
'''
EXPECTED = [b"true",b"true",b"6",b"true",b"previous",b"true",b"ABC123",
            b"ABC123",b"true",b"true",b"ABC123",b"true",b"true",b"true",
            b"true",b"6",b"true",b"true",b"true",b"true"]
INVALID = '''let out=bytes_from("prior")
let size=-7
let h=file_handle()
say path_info(&bad,&mut size)==PathStatus.InvalidPath
say size
say dir_list(&bad,&mut out,128)==DirStatus.InvalidPath
say try_read_file(&bad,&mut out,128)==FileStatus.InvalidPath
say try_write_file_new(&bad,&out)==FileStatus.InvalidPath
let dest=bytes_from("should-not-exist")
say copy_file_new(&bad,&dest,128)==FileStatus.InvalidPath
say copy_file_new(&dest,&bad,128)==FileStatus.InvalidPath
say file_open_read(&bad,&mut h)==HandleStatus.InvalidPath
say file_open_write_new(&bad,&mut h)==HandleStatus.InvalidPath
say not file_is_open(&h)
say_utf8(&out)
'''
INVALID_EXPECTED=[b"true",b"-7"]+[b"true"]*8+[b"prior"]

@unittest.skipUnless(CC,"native C compiler required")
class PathEncoding(unittest.TestCase):
    def execute(self, root, code, sanitize=False, check=True):
        exe=root/("encoding.exe" if os.name=="nt" else "encoding")
        if exe.exists():exe.unlink()
        if sanitize:
            c=root/"encoding.c";c.write_text(emit_c(code),encoding="utf-8")
            subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP","-fsanitize=undefined",
                            "-fno-sanitize-recover=all",str(c),"-o",str(exe)],check=True,timeout=60)
        else:build_native(code,exe,compiler=CC)
        r=subprocess.run([str(exe)],cwd=root,capture_output=True,check=check,timeout=15)
        if check:self.assertEqual(r.stderr,b"")
        return r

    def test_unicode_roundtrip_all_file_apis(self):
        for sanitize in (False,True) if sys.platform.startswith("linux") else (False,):
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);folder=root/"資料🌍";folder.mkdir()
                (folder/"β😀.txt").write_bytes(b"ABC123")
                r=self.execute(root,ROUNDTRIP,sanitize)
                self.assertEqual(r.stdout.splitlines(),EXPECTED)
                self.assertEqual({p.name:p.read_bytes() for p in folder.iterdir()},
                    {n:b"ABC123" for n in ("β😀.txt","コピー😀","写✍","新","保存")})
                r=self.execute(root,'let p=bytes_from("資料🌍/β😀.txt")\nlet data=bytes_from("changed")\nsay write_file_new(&p,&data)\n',check=False)
                self.assertNotEqual(r.returncode,0)
                self.assertIn(b"cannot create new output file",r.stderr)
                self.assertEqual((folder/"β😀.txt").read_bytes(),b"ABC123")

    def test_nul_empty_and_oversize_rejected_without_side_effect(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/"prior").write_bytes(b"intact")
            for code in ('let bad=bytes_from("prior")\nlet nul=buffer(1)\nappend_bytes(&mut bad,&nul)\n',
                         'let bad=buffer(0)\n',
                         'let bad=buffer(4097)\nfor i in 0..4097\n    bad[i]=u8(97)\nend\n'):
                r=self.execute(root,code+INVALID)
                self.assertEqual(r.stdout.splitlines(),INVALID_EXPECTED)
                self.assertEqual((root/"prior").read_bytes(),b"intact")
                self.assertFalse((root/"should-not-exist").exists())

    @unittest.skipUnless(os.name=="nt","Windows strict UTF-8 path validation")
    def test_windows_malformed_utf8(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for raw in (b"\xff",b"\xc0\xaf",b"\xed\xa0\x80",b"\xf0\x9f",b"\x01"):
                code=f"let bad=buffer({len(raw)})\n"
                for i,ch in enumerate(raw):code+=f"bad[{i}]=u8({ch})\n"
                self.assertEqual(self.execute(root,code+INVALID).stdout.splitlines(),INVALID_EXPECTED)

    @unittest.skipIf(os.name=="nt","POSIX opaque filename bytes")
    def test_posix_raw_and_control_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folder=root/"資料🌍";folder.mkdir()
            raw=os.fsencode(folder)+b"/bad\xff\nname"
            try:
                with open(raw,"wb") as f:f.write(b"ABC123")
            except OSError as exc:
                if exc.errno==errno.EILSEQ:self.skipTest("host filesystem rejects non-UTF-8 names")
                raise
            self.assertEqual(self.execute(root,ROUNDTRIP,sys.platform.startswith("linux")).stdout.splitlines(),EXPECTED)
            with open(raw,"rb") as f:self.assertEqual(f.read(),b"ABC123")
            self.assertEqual((folder/"コピー😀").read_bytes(),b"ABC123")
