"""Native enum typing, exhaustive branches, ownership and recoverable I/O."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

from rivet import run_source
from rivet.errors import RivetError
from rivet.native import build_native, emit_c

CC = next((c for c in ("clang", "gcc", "cc") if shutil.which(c)), None)
DECL = "enum Mode\n Ready\n Busy\nend\n"


class EnumTypeTests(unittest.TestCase):
    def test_invalid_enum_and_match(self):
        cases = [
            "enum E\nend\n",
            "enum E\n A\n A\nend\n",
            "enum FileStatus\n A\nend\n",
            DECL + "let a=Mode.Missing\n",
            DECL + "let a:Mode=1\n",
            DECL + "let a=Mode.Ready\nsay a+1\n",
            DECL + "let a=Mode.Ready\nsay a==1\n",
            DECL + "match Mode.Ready\ncase Mode.Ready\nsay 1\nend\n",
            DECL + "match Mode.Ready\ncase Mode.Ready\nsay 1\ncase Mode.Ready\nsay 2\ncase Mode.Busy\nsay 3\nend\n",
            DECL + "enum Other\n Ready\nend\nmatch Mode.Ready\ncase Other.Ready\nsay 1\ncase Mode.Busy\nsay 2\nend\n",
            "match 1\ncase 1\nsay 1\nend\n",
            DECL + "match Mode.Ready\ncase Mode.Ready\nsay 1\ncase 1\nsay 2\nend\n",
            DECL + "fn f():i64\nmatch Mode.Ready\ncase Mode.Ready\nreturn 1\ncase Mode.Busy\nsay 2\nend\nend\n",
        ]
        for src in cases:
            with self.subTest(src=src), self.assertRaises(RivetError):
                emit_c(src)

    def test_ownership_after_match_is_conservative(self):
        src = DECL + """let b=buffer(2)
match Mode.Ready
case Mode.Ready
    let moved=move(b)
case Mode.Busy
    say len(b)
end
say len(b)
"""
        with self.assertRaisesRegex(RivetError, "possibly moved"):
            emit_c(src)

    def test_copy_permissions_and_exit_guards(self):
        cases = [
            "let p=buffer(1)\ncopy_file_new(&p,&mut p,1)\n",
            "let p=buffer(1)\ncopy_file_new(&p,&p,true)\n",
            "fn f(p:&bytes):bool\nrequires copy_file_new(&p,&p,1)==FileStatus.Ok\nreturn true\nend\n",
            "fn f():i64\nexit_status(1)\nreturn 2\nend\n",
            "let x=exit_status(1)\n",
            "exit_status(true)\n",
        ]
        for src in cases:
            with self.subTest(src=src), self.assertRaises(RivetError):
                emit_c(src)

    def test_legacy_contextual_names_still_work(self):
        result = []
        run_source("let enum=1\nlet match=2\nlet case=3\nsay enum+match+case\n", output=result.append)
        self.assertEqual(result, ["6"])


@unittest.skipUnless(CC, "C compiler required")
class EnumExecutionTests(unittest.TestCase):
    def build(self, source, root, **kwargs):
        path = root / ("test.exe" if os.name == "nt" else "test")
        build_native(source, path, compiler=CC, **kwargs)
        return path

    def run_program(self, path, *args):
        return subprocess.run([str(path), *args], cwd=path.parent, capture_output=True, timeout=15)

    def test_value_records_contracts_and_match_return(self):
        src = DECL + """struct State
field mode: Mode
end
fn finish(m:Mode):Mode
    ensures result == Mode.Ready
    match m
    case Mode.Ready
        return m
    case Mode.Busy
        return Mode.Ready
    end
end
let state=State(Mode.Busy)
state.mode=finish(state.mode)
say state.mode==Mode.Ready
"""
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_program(self.build(src, Path(tmp)))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), [b"true"])

    def test_match_in_loop_and_owned_cleanup(self):
        src = DECL + """for i in 0..3
    let b=buffer(2)
    let m=Mode.Ready
    if i==1
        m=Mode.Busy
    end
    match m
    case Mode.Ready
        let a=move(b)
        say len(a)
        continue
    case Mode.Busy
        say len(b)
        break
    end
end
say 9
"""
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_program(self.build(src, Path(tmp)))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), [b"2", b"2", b"9"])

    def test_imported_enum_qualified_and_aliased(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"m.rvt").write_text(DECL+"fn get():Mode\nreturn Mode.Busy\nend\n",encoding="utf-8")
            src="""import "m.rvt" as m
from "m.rvt" import Mode as ModeAlias
let value:ModeAlias=m.get()
match value
case m.Mode.Ready
    say 0
case ModeAlias.Busy
    say 1
end
"""
            result=self.run_program(self.build(src,root,filename=str(root/"main.rvt"),module_root=root))
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout.splitlines(),[b"1"])

    def test_copy_statuses_and_bytes(self):
        src=Path("examples/systems/copy_cli.rvt").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=self.build(src,root)
            data=bytes(range(256))*256
            (root/"input.bin").write_bytes(data)
            result=self.run_program(path,"input.bin","output.bin")
            self.assertEqual((result.returncode,result.stdout.splitlines(),result.stderr),(0,[b"0"],b""))
            self.assertEqual((root/"output.bin").read_bytes(),data)
            result=self.run_program(path,"input.bin","output.bin")
            self.assertEqual(result.returncode,8,result.stderr)
            self.assertEqual((root/"output.bin").read_bytes(),data)
            self.assertEqual(self.run_program(path,"missing.bin","new.bin").returncode,5)
            self.assertFalse((root/"new.bin").exists())
            self.assertEqual(self.run_program(path).returncode,2)
            self.assertEqual(self.run_program(path,"","new.bin").returncode,3)
            self.assertEqual((root/"input.bin").read_bytes(),data)
            (root/"empty.bin").write_bytes(b"")
            self.assertEqual(self.run_program(path,"empty.bin","empty-copy.bin").returncode,0)
            self.assertEqual((root/"empty-copy.bin").read_bytes(),b"")
            boundary=bytes(range(256))*65536
            (root/"boundary.bin").write_bytes(boundary)
            self.assertEqual(self.run_program(path,"boundary.bin","boundary-copy.bin").returncode,0)
            self.assertEqual((root/"boundary-copy.bin").read_bytes(),boundary)
            with (root/"boundary.bin").open("ab") as file:
                file.write(b"x")
            self.assertEqual(self.run_program(path,"boundary.bin","oversize.bin").returncode,7)
            self.assertFalse((root/"oversize.bin").exists())

    def test_invalid_limit_and_exit_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            src="""let a=arg_bytes(0)
let b=arg_bytes(1)
say copy_file_new(&a,&b,-1)==FileStatus.InvalidLimit
exit_status(126)
"""
            result=self.run_program(self.build(src,root),"x","y")
            self.assertEqual(result.stdout.splitlines(),[b"true"])
            self.assertNotEqual(result.returncode,0)
            self.assertIn(b"exit status out of range",result.stderr)
            self.assertFalse((root/"y").exists())


if __name__ == "__main__":
    unittest.main()
