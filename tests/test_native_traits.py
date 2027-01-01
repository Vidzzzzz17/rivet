"""Native static trait declarations, implementations and checked dispatch."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rivet.errors import RivetError
from rivet.native import build_native, emit_c
from rivet.formatter import format_source
from rivet.lsp import analyze

CC = next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
TRAIT="trait Measure\nfn measure(value:&Self):i64\nend\n"
RECORD="struct Meter\nfield value:i64\nend\n"
FUNC="fn measure_meter(value:&Meter):i64 = value.value\n"
IMPL="impl Measure for Meter\nmeasure=measure_meter\nend\n"
GENERIC="fn measure_twice[T: Measure](value:&T):i64 = Measure.measure[T](&value)*2\n"
VALID=TRAIT+RECORD+FUNC+IMPL+GENERIC

class TraitChecks(unittest.TestCase):
    def test_direct_and_generic_dispatch(self):
        emit_c(VALID+"let m=Meter(7)\nsay Measure.measure[Meter](&m)\nsay measure_twice[Meter](&m)\n")

    def test_invalid_or_incomplete_impl_rejected_even_when_unused(self):
        for impl in (
            "impl Measure for Meter\nend\n",
            "impl Measure for Meter\nmeasure=missing\nend\n",
            "impl Measure for Meter\nmeasure=measure_meter\nmeasure=measure_meter\nend\n",
            "impl Measure for Meter\nnot_a_method=measure_meter\nend\n",
            IMPL+IMPL,
            "impl Unknown for Meter\nmeasure=measure_meter\nend\n",
            "impl Measure for Unknown\nmeasure=measure_meter\nend\n",
        ):
            with self.subTest(impl=impl),self.assertRaises(RivetError):
                emit_c(TRAIT+RECORD+FUNC+impl)

    def test_signature_rejections(self):
        for fn in ("fn measure_meter(value:Meter):i64 = value.value\n",
                   "fn measure_meter(value:&mut Meter):i64 = value.value\n",
                   "fn measure_meter(value:&Meter):bool = true\n",
                   "fn measure_meter(value:&Meter, other:i64):i64 = other\n",
                   "fn measure_meter[T](value:&T):i64 = 1\n"):
            with self.subTest(fn=fn),self.assertRaisesRegex(RivetError,"incompatible signature"):
                emit_c(TRAIT+RECORD+fn+IMPL)

    def test_invalid_trait_signatures(self):
        for declaration in (
            "trait Measure\nend\n",
            "trait Measure\nfn f(x:i64):i64\nend\n",
            "trait Measure\nfn f(x:&Self):&Self\nend\n",
            "trait Measure\nfn f(x:&Self,x:i64):i64\nend\n",
            "trait Measure\nfn f(x:&Self):i64\nfn f(x:&Self):i64\nend\n",
            TRAIT+TRAIT,
            TRAIT+"struct Measure\nfield x:i64\nend\n",
            "trait Number\nfn f(x:Self):i64\nend\n",
        ):
            with self.subTest(declaration=declaration),self.assertRaises(RivetError):
                emit_c(declaration)

    def test_bound_rejects_unimplemented_scalar_and_data(self):
        for src in (VALID+"let v=1\nsay measure_twice[i64](&v)\n",
                    VALID+"let v=1\nsay Measure.measure[i64](&v)\n",
                    VALID+"let v=Meter(1)\nsay Measure.unknown[Meter](&v)\n",
                    VALID+"let v=Meter(1)\nsay Measure.measure[Meter,i64](&v)\n",
                    VALID+"let v=Meter(1)\nsay Measure.measure(&v)\n"):
            with self.subTest(src=src),self.assertRaises(RivetError):
                emit_c(src)

    def test_multiple_methods_and_conflicting_implementations(self):
        trait="trait Transform\nfn read(x:&Self):i64\nfn make(x:i64,seed:Self):Self\nend\n"
        funcs="fn get(x:&i64):i64 = x\nfn make(x:i64,seed:i64):i64 = x+seed\n"
        impl="impl Transform for i64\nread=get\nmake=make\nend\n"
        emit_c(trait+funcs+impl+"let n=Transform.make[i64](2,5)\nsay Transform.read[i64](&n)\n")
        with self.assertRaisesRegex(RivetError,"every method exactly once"):
            emit_c(trait+funcs+"impl Transform for i64\nread=get\nend\n")

    def test_foreign_and_effectful_calls_remain_restricted(self):
        with self.assertRaisesRegex(RivetError,"incompatible signature"):
            emit_c("trait Apply\nfn apply(x:Self):i64\nend\n"
                   "extern fn f(x:i64):i64 as rivet_ffi_apply\nimpl Apply for i64\napply=f\nend\n")
        # Indirect dispatch in a contract must not bypass existing effect rules.
        effect="trait Apply\nfn apply(x:Self):i64\nend\nfn f(x:i64):i64\nsay x\nreturn x\nend\nimpl Apply for i64\napply=f\nend\n"
        with self.assertRaises(RivetError):
            emit_c(effect+"fn g(x:i64):i64\nrequires Apply.apply[i64](x)>0\nreturn x\nend\nsay g(3)\n")

    def test_trait_bound_on_generic_record(self):
        src=TRAIT+RECORD+"struct Box[T: Measure]\nfield value:T\nend\n"+FUNC+IMPL
        emit_c(src+"let box=Box[Meter](Meter(4))\nsay box.value.value\n")
        with self.assertRaisesRegex(RivetError,"does not satisfy bound"):
            emit_c(src+"let box=Box[i64](4)\n")

    def test_borrow_rules_not_bypassed(self):
        src=("trait Update\nfn set(x:&mut Self,y:&Self):i64\nend\n"
             "fn change(x:&mut i64,y:&i64):i64\nx=y\nreturn x\nend\n"
             "impl Update for i64\nset=change\nend\n")
        emit_c(src+"let x=1\nlet y=2\nsay Update.set[i64](&mut x,&y)\n")
        with self.assertRaisesRegex(RivetError,"Conflicting loans"):
            emit_c(src+"let x=1\nsay Update.set[i64](&mut x,&x)\n")

    def test_no_runtime_dispatch(self):
        constrained=TRAIT+RECORD+FUNC+IMPL+"let m=Meter(7)\nsay Measure.measure[Meter](&m)\n"
        direct="\n"*TRAIT.count("\n")+RECORD+FUNC+"\n"*IMPL.count("\n")+"let m=Meter(7)\nsay measure_meter(&m)\n"
        self.assertEqual(emit_c(constrained),emit_c(direct))

    def test_impl_function_validation_is_not_skipped(self):
        src=TRAIT+RECORD+"fn measure_meter(value:&Meter):i64 = true\n"+IMPL
        with self.assertRaises(RivetError):
            emit_c(src)

    def test_traits_single_translation_unit_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"trait.rvt").write_text(TRAIT,encoding="utf-8")
            with self.assertRaisesRegex(RivetError,"single source file"):
                emit_c('import "trait.rvt" as t\n',filename=str(root/"main.rvt"),module_root=root)

    def test_trait_symbol_and_formatting(self):
        source=TRAIT+RECORD+FUNC+IMPL
        fmt=format_source(source)
        self.assertIn("trait Measure\n    fn measure",fmt)
        self.assertIn("impl Measure for Meter\n    measure=",fmt)
        diagnostics,symbols=analyze(fmt,"native","file:///test.rvt")
        self.assertEqual(diagnostics,[])
        self.assertIn(("Measure",11),[(x["name"],x["kind"]) for x in symbols])

    def test_managed_mode_remains_unchanged(self):
        from rivet.lexer import Lexer
        from rivet.parser import Parser
        src="let trait=1\nlet impl=2\nsay trait+impl\n"
        Parser(Lexer(src).tokenize(),src).parse()

@unittest.skipUnless(CC,"C compiler required")
class TraitExecution(unittest.TestCase):
    def test_native_trait_demo(self):
        source=Path("examples/systems/static_traits.rvt").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/("demo.exe" if os.name=="nt" else "demo")
            build_native(source,exe,compiler=CC)
            p=subprocess.run([str(exe)],capture_output=True,timeout=10)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),[b"42",b"18"])

if __name__=="__main__":
    unittest.main()
