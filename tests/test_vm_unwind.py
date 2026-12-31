"""Control-flow regression tests across interpreter, VM, optimized VM and RVTC."""
import json
import tempfile
from pathlib import Path
import unittest

from rivet import compile_source, run_source
from rivet.bytecode import OpCode
from rivet.bytecode_io import load_bytecode, save_bytecode
from rivet.errors import RivetError
from rivet.vm import VirtualMachine


class VMUnwindTests(unittest.TestCase):
    def compare(self, source, expected):
        for engine, optimize in (("interp", True), ("vm", False), ("vm", True)):
            with self.subTest(engine=engine, optimize=optimize):
                out=[]
                run_source(source,engine=engine,optimize=optimize,output=out.append)
                self.assertEqual(out,expected)
        with tempfile.TemporaryDirectory() as temp:
            path=str(Path(temp)/"test.rvtc")
            save_bytecode(compile_source(source),path)
            out=[]
            VirtualMachine(output=out.append).execute_code(load_bytecode(path))
            self.assertEqual(out,expected)

    def test_break_and_continue_for_and_while(self):
        self.compare("""let count=0
for i in 0..3
try
break
finally
count+=1
end
end
say count
for i in 0..3
try
continue
finally
count+=1
end
end
say count
while true
try
break
finally
count+=1
end
end
say count
let i=0
while i<3
try
i+=1
continue
finally
count+=1
end
end
say count
""",["1","4","5","8"])

    def test_nested_return_and_none(self):
        self.compare("""fn answer()
try
try
return 42
finally
say "inner"
end
finally
say "outer"
end
end
say answer()
fn no_value()
try
return
finally
say "no value"
end
end
no_value()
say "done"
""",["inner","outer","42","no value","done"])

    def test_nested_break_unwinds_and_leaves_outer_iterator_intact(self):
        self.compare("""for i in 0..2
try
for j in 0..3
try
try
break
finally
say i*10+j
end
finally
say "inner done"
end
end
say i
finally
say "outer done"
end
end
say "end"
""",["0","inner done","0","outer done","10","inner done","1","outer done","end"])

    def test_catch_break_continue_and_return(self):
        self.compare("""for i in 0..3
try
throw "original"
catch e
if i==1
break
end
continue
finally
say i
end
end
fn f()
try
throw "error"
catch e
return 7
finally
say "cleanup"
end
end
say f()
""",["0","1","cleanup","7"])

    def test_finally_overrides_return_and_break(self):
        self.compare("""fn f()
try
return 1
finally
return 2
end
end
say f()
let count=0
for i in 0..3
try
break
finally
count+=1
continue
end
end
say count
fn g()
for i in 0..2
try
return 1
finally
break
end
end
return 9
end
say g()
""",["2","3","9"])

    def test_nested_normal_finalizer_and_internal_loop_keep_pending_return(self):
        self.compare("""fn f()
try
return 42
finally
for i in 0..3
try
if i==1
continue
end
say i
finally
say "iteration"
end
end
try
say "normal"
finally
say "nested cleanup"
end
say "outer cleanup done"
end
end
say f()
""",["0","iteration","iteration","2","iteration","normal","nested cleanup","outer cleanup done","42"])

    def test_handled_exception_inside_finally_keeps_pending_return(self):
        self.compare("""fn f()
try
return 42
finally
try
throw "handled inside finally"
catch e
say "caught"
finally
say "inner cleanup"
end
say "outer cleanup"
end
end
say f()
""",["caught","inner cleanup","outer cleanup","42"])

    def test_exception_from_finally_replaces_return_and_runs_outer_cleanup(self):
        self.compare("""fn f()
try
try
return 1
finally
throw "replacement"
end
finally
say "outer finally"
end
end
try
say f()
catch e
say e.message
end
""",["outer finally","replacement"])

    def test_return_from_finally_overrides_exception(self):
        self.compare("""fn f()
try
throw "discard"
finally
return 8
end
end
say f()
""",["8"])

    def test_nested_exception_unwinds_finally_and_catch(self):
        self.compare("""try
try
try
throw "original"
finally
try
throw "inner"
catch e
say e.message
end
say "inner finalizer"
end
finally
say "outer finalizer"
end
catch e
say e.message
end
""",["inner","inner finalizer","outer finalizer","original"])

    def test_uncaught_error_still_runs_all_cleanup_before_propagation(self):
        source="""try
try
throw "unhandled"
finally
say "inner"
end
finally
say "outer"
end
"""
        for engine,optimize in (("interp",True),("vm",False),("vm",True)):
            out=[]
            with self.assertRaisesRegex(RivetError,"unhandled"):
                run_source(source,engine=engine,optimize=optimize,output=out.append)
            self.assertEqual(out,["inner","outer"])

    def test_illegal_module_return_rejected(self):
        with self.assertRaisesRegex(RivetError,"return.*outside of a function"):
            compile_source("return 1\n")
        with self.assertRaisesRegex(RivetError,"return.*outside of a function"):
            run_source("return 1\n",engine="interp")

    def test_ordinary_loop_keeps_direct_jumps(self):
        code=compile_source("for i in 0..3\nif i==1\ncontinue\nend\nsay i\nend\n")
        self.assertNotIn(OpCode.UNWIND_JUMP,[i.op for i in code.instructions])
        code=compile_source("for i in 0..3\ntry\nbreak\nfinally\nsay 1\nend\nend\n")
        self.assertIn(OpCode.UNWIND_JUMP,[i.op for i in code.instructions])

    def test_invalid_loop_control_cannot_crash_or_be_silently_ignored(self):
        for command in ("break","continue"):
            for source in (command+"\n", "fn f()\n"+command+"\nend\nf()\n",
                           "for i in 0..2\nfn f()\n"+command+"\nend\nf()\nend\n"):
                with self.subTest(source=source),self.assertRaisesRegex(RivetError,command+".*outside of a loop"):
                    compile_source(source)
            with self.assertRaisesRegex(RivetError,command+".*outside of a loop"):
                run_source(command+"\n",engine="interp")

    def test_seeded_nested_control_flow_differential(self):
        import random
        rng=random.Random(17)
        leaves=["break","continue","return 7",'throw "err"','say "leaf"']
        def nested(depth):
            if depth<=0 or rng.randrange(3)==0:
                return rng.choice(leaves)+"\n"
            parts=["try\n",nested(depth-1)]
            if rng.randrange(2):
                parts.extend(["catch e\n",nested(depth-1)])
            parts.extend(["finally\n",nested(depth-1),"end\n"])
            return "".join(parts)
        for i in range(150):
            source=("fn f()\nfor i in 0..2\n"+nested(3)+"end\nreturn 99\nend\n"
                    'try\nsay f()\ncatch e\nsay e.message\nfinally\nsay "end"\nend\n')
            expected=[]
            run_source(source,engine="interp",output=expected.append)
            with self.subTest(case=i):
                self.compare(source,expected)

    def test_malformed_structured_jump_diagnosed(self):
        from rivet.bytecode import CodeObject, Instruction
        for value in (None, (0,0,-1,0), (99,0,0,0), (0,True,0,0)):
            code=CodeObject("invalid",instructions=[Instruction(OpCode.UNWIND_JUMP,value)])
            with self.assertRaisesRegex(RivetError,"Invalid structured jump"):
                VirtualMachine().execute_code(code)
        code=CodeObject("invalid",instructions=[Instruction(OpCode.END_FINALLY)])
        with self.assertRaisesRegex(RivetError,"Finally stack is empty"):
            VirtualMachine().execute_code(code)

    def test_old_bytecode_rejected_with_recompile_guidance(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"old.rvtc"
            save_bytecode(compile_source("say 42\n"),str(path))
            data=json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["version"],2)
            data["version"]=1
            path.write_text(json.dumps(data),encoding="utf-8")
            with self.assertRaisesRegex(RivetError,"Recompile from .rvt source"):
                load_bytecode(str(path))
