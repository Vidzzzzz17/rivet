"""Native CLI argument losslessness and actual filesystem interoperability."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from rivet.errors import RivetError
from rivet.native import build_native, emit_c, emit_library, _windows_argv_flags

CC = next((x for x in ("clang", "gcc", "cc") if shutil.which(x)), None)
DUMP = '''say arg_count()
for i in 0..arg_count()
    let data=arg_bytes(i)
    say len(data)
    for j in 0..len(data)
        say i64(data[j])
    end
end
'''
MARKER = "#define RIVET_ARGS 1\n"

class ArgumentLowering(unittest.TestCase):
    def test_wide_entry_feature_only_for_argument_users(self):
        for src in ("say arg_count()\n", "let b=arg_bytes(0)\nsay len(b)\n",
                    "fn get(i:i64):bytes\nreturn arg_bytes(i)\nend\nlet x=get(0)\nsay len(x)\n"):
            code=emit_c(src)
            self.assertIn(MARKER,code)
            self.assertIn("int wmain(int argc, wchar_t **argv)",code)
        self.assertNotIn(MARKER,emit_c("say 42\n"))
        lib,_=emit_library("fn f():i64=42\n",["f"])
        self.assertNotIn(MARKER,lib)
        with self.assertRaises(RivetError):
            emit_library("fn f():i64=arg_count()\n",["f"])

    def test_linker_target_selection_fails_closed(self):
        with patch("rivet.native.os.name","nt"),patch("rivet.native.subprocess.run") as run:
            self.assertEqual(_windows_argv_flags("clang",""),[])
            run.assert_not_called()
            for name,want in (("x86_64-pc-windows-msvc",["-Xlinker","/entry:wmainCRTStartup"]),
                              ("x86_64-w64-mingw32",["-municode"]),
                              ("aarch64-w64-windows-gnu",["-municode"])):
                run.return_value.stdout=name+"\n"
                self.assertEqual(_windows_argv_flags("clang",MARKER),want)
            run.return_value.stdout="x86_64-unknown-linux-gnu"
            with self.assertRaisesRegex(RivetError,"Unsupported Windows compiler target"):
                _windows_argv_flags("clang",MARKER)
            run.side_effect=OSError("unavailable")
            with self.assertRaisesRegex(RivetError,"Cannot determine Windows compiler target"):
                _windows_argv_flags("clang",MARKER)

@unittest.skipUnless(CC,"native C compiler required")
class NativeArguments(unittest.TestCase):
    def binary(self, root, src=DUMP, name="args", sanitize=False):
        output=root/(name+(".exe" if os.name=="nt" else ""))
        if sanitize:
            c=root/(name+".c");generated=emit_c(src);c.write_text(generated,encoding="utf-8")
            subprocess.run([CC,"-std=c11","-O2","-DRIVET_TRACK_HEAP",
                "-fsanitize=undefined","-fno-sanitize-recover=all",
                *_windows_argv_flags(CC,generated),str(c),"-o",str(output)],
                check=True,timeout=60)
        else:build_native(src,output,compiler=CC)
        return output

    def check_dump(self, path, args, expected):
        lines=[str(len(expected)).encode()]
        for value in expected:
            lines.extend([str(len(value)).encode(),*(str(x).encode() for x in value)])
        r=subprocess.run([str(path),*args],cwd=path.parent,capture_output=True,timeout=15,check=True)
        self.assertEqual(r.stderr,b"")
        self.assertEqual(r.stdout.splitlines(),lines)

    def test_quoted_empty_unicode_and_long_arguments(self):
        args=["","hello world","資料🌍","नमस्ते","β\t😀","a\"b","end\\",
              'a b\\', 'x\\\"y', "\\", "e\u0301", "z"*8192]
        expected=[a.encode("utf-8") if os.name=="nt" else os.fsencode(a) for a in args]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for sanitizer in (False,True) if sys.platform.startswith("linux") else (False,):
                exe=self.binary(root,name="with space" if not sanitizer else "sanitized",sanitize=sanitizer)
                self.check_dump(exe,args,expected)
                self.check_dump(exe,[],[])
                self.check_dump(exe,[""],[b""])

    @unittest.skipIf(os.name=="nt","POSIX opaque argument bytes")
    def test_posix_invalid_utf8_and_newline_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=self.binary(Path(tmp))
            args=[b"\xff\xfe",b"newline\n\xff",b"",b"' \\"]
            self.check_dump(exe,args,args)

    @unittest.skipUnless(os.name=="nt","Windows UTF-16 command line")
    def test_windows_unpaired_surrogates_fail_when_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=self.binary(Path(tmp),"let a=arg_bytes(0)\nsay len(a)\n")
            for arg in ("\ud800","x\udc00y"):
                r=subprocess.run([str(exe),arg],capture_output=True,timeout=15)
                self.assertEqual(r.returncode,1,r.stderr)
                self.assertEqual(r.stdout,b"")
                self.assertIn(b"invalid UTF-16 command-line argument",r.stderr)

    def test_unicode_cli_copy_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);parent=root/"資料 🌍";parent.mkdir()
            src="資料 🌍/β😀 source.bin";target="資料 🌍/नया copy.bin"
            original=bytes(range(256))*8
            (root/src).write_bytes(original)
            exe=self.binary(root,Path("examples/systems/copy_cli.rvt").read_text(encoding="utf-8"))
            r=subprocess.run([str(exe),src,target],cwd=root,capture_output=True,timeout=15)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual((root/target).read_bytes(),original)
            (root/target).write_bytes(b"preserve")
            r=subprocess.run([str(exe),src,target],cwd=root,capture_output=True,timeout=15)
            self.assertEqual(r.returncode,8,r.stderr)
            self.assertEqual((root/target).read_bytes(),b"preserve")
            self.assertEqual((root/src).read_bytes(),original)
