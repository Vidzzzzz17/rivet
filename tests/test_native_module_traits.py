"""Qualified native trait identities, imported implementations and conformance."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c
from rivet.lsp import analyze

CC = next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
API = """trait Measure
    fn measure(value:&Self):i64
end
fn twice[T:Measure](value:&T):i64 = Measure.measure[T](&value)*2
"""
DATA = """struct Meter
    field value:i64
end
fn read(value:&Meter):i64 = value.value
"""
IMPLEMENTATION = """import "api.rvt" as api
import "data.rvt" as data
impl api.Measure for data.Meter
    measure=data.read
end
"""
START = """import "api.rvt" as api
import "data.rvt" as data
import "implementation.rvt" as implementation
"""

class ModuleTraitChecks(unittest.TestCase):
    def with_project(self,source,files=None):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            defaults={"api.rvt":API,"data.rvt":DATA,"implementation.rvt":IMPLEMENTATION}
            defaults.update(files or {})
            for name,content in defaults.items():
                (root/name).write_text(content,encoding="utf-8")
            return emit_c(source,filename=str(root/"main.rvt"),module_root=root)

    def test_qualified_trait_bound_and_generic_dispatch(self):
        self.with_project(START+'fn again[T:api.Measure](x:&T):i64 = api.Measure.measure[T](&x)*2\n'
                          'let m=data.Meter(21)\nsay api.twice[data.Meter](&m)\nsay again[data.Meter](&m)\n')

    def test_imported_alias_bound_and_dispatch(self):
        self.with_project('from "api.rvt" import Measure as M\nfrom "data.rvt" import Meter as Meters, read as get\n'
                          'impl M for Meters\nmeasure=get\nend\n'
                          'fn f[T:M](x:&T):i64 = M.measure[T](&x)\nlet m=Meters(5)\nsay f[Meters](&m)\n')

    def test_bound_on_imported_generic_data(self):
        self.with_project(START+'struct Box[T:api.Measure]\nfield item:T\nend\n'
                          'let data_box=Box[data.Meter](data.Meter(8))\nsay data_box.item.value\n')

    def test_duplicate_import_does_not_duplicate_trait_or_impl(self):
        self.with_project(START+'import "implementation.rvt" as repeat\n'
                          'let m=data.Meter(3)\nsay api.Measure.measure[data.Meter](&m)\n')

    def test_same_trait_name_separate_namespaces(self):
        source=START+'import "other.rvt" as other\nimpl other.Measure for data.Meter\nmeasure=data.read\nend\n'
        self.with_project(source+'let m=data.Meter(4)\nsay api.Measure.measure[data.Meter](&m)\nsay other.Measure.measure[data.Meter](&m)\n',{"other.rvt":API})

    def test_missing_implementation_rejects_different_nominal_type(self):
        with self.assertRaisesRegex(RivetError,"does not satisfy"):
            self.with_project(START+'import "other.rvt" as other\nlet m=other.Meter(4)\nsay api.twice[other.Meter](&m)\n',{"other.rvt":DATA})

    def test_duplicate_impl_by_different_alias_rejected(self):
        with self.assertRaisesRegex(RivetError,"Duplicate trait implementation"):
            self.with_project(START+'import "api.rvt" as second\nimpl second.Measure for data.Meter\nmeasure=data.read\nend\n')

    def test_qualified_wrong_signature_and_unknown_symbols_rejected(self):
        for source,pattern in (
            ('import "api.rvt" as api\nimport "data.rvt" as data\nimpl api.Measure for i64\nmeasure=data.read\nend\n',"incompatible signature"),
            ('import "api.rvt" as api\nfn f[T:api.Missing](x:T):T = x\n',"Unknown native module symbol"),
            ('import "api.rvt" as api\nimport "data.rvt" as data\nimpl api.Measure for data.Missing\nmeasure=data.read\nend\n',"Unknown native module symbol"),
            ('import "api.rvt" as api\nimport "data.rvt" as data\nimpl api.Measure for data.Meter\nmeasure=data.missing\nend\n',"Unknown native module symbol"),
        ):
            with self.subTest(source=source),self.assertRaisesRegex(RivetError,pattern):
                self.with_project(source)

    def test_trait_names_cannot_shadow_builtin_families(self):
        with self.assertRaisesRegex(RivetError,"Reserved trait name"):
            self.with_project('import "bad.rvt" as bad\n',{"bad.rvt":API.replace("Measure","Number")})
        with self.assertRaisesRegex(RivetError,"Imported trait alias shadows"):
            self.with_project('from "api.rvt" import Measure as Number\n')

    def test_impl_module_does_not_smuggle_executable_code(self):
        with self.assertRaisesRegex(RivetError,"declarations only"):
            self.with_project('import "implementation.rvt" as implementation\n',{"implementation.rvt":IMPLEMENTATION+'say 3\n'})

    def test_trait_signature_self_context_not_module_symbol(self):
        self.with_project(START+'let v=data.Meter(1)\nsay api.twice[data.Meter](&v)\n',
                          {"api.rvt":"struct Self\nfield value:i64\nend\n"+API})

    def test_imported_trait_syntax_in_lsp(self):
        diagnostics,symbols=analyze('import "api.rvt" as api\nfn f[T:api.Measure](x:&T):i64 = api.Measure.measure[T](&x)\n',"native","file:///test.rvt")
        self.assertEqual(len(diagnostics),1)
        self.assertEqual(diagnostics[0]["code"],"ModuleResolutionDisabled")
        self.assertIn("f",[x["name"] for x in symbols])

@unittest.skipUnless(CC,"C compiler required")
class ModuleTraitExecution(unittest.TestCase):
    def test_locked_project_build_and_tampered_impl(self):
        from rivet.project import lock_project,check_project,verify_project,build_project,ProjectError
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"project"
            shutil.copytree(Path("examples/systems/trait_project"),root)
            check_project(root)
            lock_project(root)
            verify_project(root)
            exe=build_project(root,CC)
            res=subprocess.run([str(exe)],capture_output=True,timeout=10)
            self.assertEqual(res.returncode,0,res.stderr)
            self.assertEqual(res.stdout.splitlines(),[b"42",b"42",b"21"])
            impl=root/"implementation.rvt"
            impl.write_text(impl.read_text(encoding="utf-8")+"\n# changed\n",encoding="utf-8")
            with self.assertRaisesRegex(ProjectError,"stale"):
                verify_project(root)

    def test_real_project_native_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name,content in {"api.rvt":API,"data.rvt":DATA,"implementation.rvt":IMPLEMENTATION}.items():
                (root/name).write_text(content,encoding="utf-8")
            src=START+'let m=data.Meter(21)\nsay api.twice[data.Meter](&m)\nsay api.Measure.measure[data.Meter](&m)\n'
            exe=root/("test.exe" if os.name=="nt" else "test")
            build_native(src,exe,compiler=CC,filename=str(root/"main.rvt"),module_root=root)
            res=subprocess.run([str(exe)],capture_output=True,timeout=10)
        self.assertEqual(res.returncode,0,res.stderr)
        self.assertEqual(res.stdout.splitlines(),[b"42",b"21"])

if __name__=="__main__":
    unittest.main()
