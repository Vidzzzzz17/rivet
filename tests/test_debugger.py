"""Managed VM debugger: real source/serialized CLI, live values, bounded inspection."""
from __future__ import annotations

import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from rivet import compile_source
from rivet.bytecode import OpCode
from rivet.debugger import Debugger, debug_file, preview_value, visible_locals
from rivet.runtime import Environment, RivetMap, RivetInstance, RivetStruct
from rivet.errors import SourceSpan
from rivet.vm import VirtualMachine


ROOT = Path(__file__).resolve().parents[1]
FUNCTION = """fn double(x)
    let local = x + 1
    return local * 2
end
let count = 20
let result = double(count)
say result
"""


class DebuggerTests(unittest.TestCase):
    def run_debug(self, source, commands, *args):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.rvt"
            p.write_text(source, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-m", "rivet", "debug", str(p), *args],
                input=commands, text=True, cwd=ROOT, capture_output=True, timeout=10,
            )

    def test_real_cli_break_step_locals_and_continue(self):
        result = self.run_debug(FUNCTION, "break 2\ncontinue\nlocals\nstep\nprint local\ncontinue\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "42")
        self.assertIn("Breakpoint set:", result.stderr)
        self.assertIn(":2 in double", result.stderr)
        self.assertIn("x = 20", result.stderr)
        self.assertNotIn("local = 21", result.stderr.split("Paused:")[1])
        self.assertIn(":3 in double", result.stderr)
        self.assertIn("local = 21", result.stderr)
        self.assertIn("Program completed", result.stderr)

    def test_serialized_bytecode_uses_embedded_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.rvt"
            bc = p.with_suffix(".rvtc")
            p.write_text(FUNCTION, encoding="utf-8")
            compiled = subprocess.run([sys.executable,"-m","rivet","compile",str(p),"-o",str(bc)],
                                      capture_output=True, text=True, cwd=ROOT, timeout=10)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            p.unlink()  # debugger lists the embedded source, never reopens this path
            result = subprocess.run(
                [sys.executable,"-m","rivet","debug",str(bc),"-b","2","--continue"],
                input="where\nlocals\nstep\nprint local\ncontinue\n",
                capture_output=True,text=True,cwd=ROOT,timeout=10,
            )
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout.strip(),"42")
            self.assertIn("let local = x + 1",result.stderr)
            self.assertIn("x = 20",result.stderr)
            self.assertIn("local = 21",result.stderr)

    def test_breakpoints_repeat_in_loop_and_clear(self):
        src="let x = 0\nwhile x < 3\n    x += 1\nend\nsay x\n"
        result=self.run_debug(src,"print x\ncontinue\nprint x\nclear 3\nbreakpoints\ncontinue\n","-b","3","--continue")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.strip(),"3")
        self.assertEqual(result.stderr.count("Breakpoint:"),2,result.stderr)
        self.assertIn("x = 0",result.stderr)
        self.assertIn("x = 1",result.stderr)
        self.assertIn("Breakpoint cleared:",result.stderr)
        self.assertIn("(no breakpoints)",result.stderr)

    def test_instruction_mode_actual_dispatch(self):
        result=self.run_debug("let x = 2 + 3\nsay x\n","stepi\nstepi\nstepi\nprint x\nstep\nprint x\ncontinue\n")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn("ip=0 LOAD_CONST",result.stderr)
        self.assertIn("ip=1 LOAD_CONST",result.stderr)
        self.assertIn("ip=2 BINARY_OP",result.stderr)
        self.assertIn("ip=3 DEFINE_VAR",result.stderr)
        self.assertIn("Unknown visible binding: x",result.stderr)
        self.assertIn("x = 5",result.stderr)
        self.assertEqual(result.stdout.strip(),"5")

    def test_invalid_non_executable_breakpoint(self):
        result=self.run_debug("# comment\n\nsay 1\n","continue\n","-b","1","--continue")
        self.assertEqual(result.returncode,2)
        self.assertIn("No executable source instruction at line 1",result.stderr)
        self.assertEqual(result.stdout,"")

    def test_aborting_before_instruction_and_eof(self):
        for commands in ["quit\n",""]:
            with self.subTest(commands=commands):
                result=self.run_debug('say "not executed"\n',commands)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(result.stdout,"")
                self.assertNotIn("Program completed",result.stderr)

    def test_budget_cannot_be_caught_in_rivet(self):
        src='try\n    while true\n        let x = 1\n    end\ncatch e\n    say "caught"\nend\n'
        result=self.run_debug(src,"","--continue","--max-instructions","30")
        self.assertEqual(result.returncode,2,result.stderr)
        self.assertIn("Instruction budget 30 exhausted",result.stderr)
        self.assertNotIn("caught",result.stdout)
        result=self.run_debug("say 1\n","continue\n","--max-instructions","0")
        self.assertEqual(result.returncode,2)
        self.assertNotIn("Traceback",result.stderr)

    def test_print_is_read_only_and_errors_bounded(self):
        result=self.run_debug("let x=7\nsay x\n","step\nprint x + 100\nprint missing\nprint x\ncontinue\n")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn("print accepts a single name",result.stderr)
        self.assertIn("Unknown visible binding: missing",result.stderr)
        self.assertIn("x = 7",result.stderr)
        self.assertEqual(result.stdout.strip(),"7")
        result=self.run_debug("say 1 / 0\n","continue\n")
        self.assertEqual(result.returncode,1,result.stderr)
        self.assertIn("Division by zero",result.stderr)
        self.assertNotIn("Traceback (most recent call last):",result.stderr)

    def test_imported_module_traced_and_breakpoint_can_target_module_function(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            main=root/"main.rvt"
            helper=root/"helper.rvt"
            main.write_text('import "helper.rvt" as helper\nsay helper.double(21)\n',encoding="utf-8")
            helper.write_text('fn double(x)\n    return x * 2\nend\n',encoding="utf-8")
            result=subprocess.run([sys.executable,"-m","rivet","debug",str(main)],
                                  input="step\nbreak 2\ncontinue\nprint x\ncontinue\n",
                                  capture_output=True,text=True,cwd=ROOT,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn("helper.rvt:1 in <module>",result.stderr)
            self.assertIn("Breakpoint set:",result.stderr)
            self.assertIn("helper.rvt:2 in double",result.stderr)
            self.assertIn("x = 21",result.stderr)
            self.assertEqual(result.stdout.strip(),"42")

    def test_bounded_preview_does_not_execute_instance_invariant(self):
        calls=[]
        struct=RivetStruct("Safe",[],{},SourceSpan(),"")
        instance=RivetInstance(struct,{"field":42},_validator=lambda _:calls.append("called"))
        self.assertEqual(preview_value(instance),"Safe{field: 42}")
        self.assertEqual(calls,[])
        cycle=[];cycle.append(cycle)
        self.assertEqual(preview_value(cycle),"[<cycle>]")
        m=RivetMap([("key",cycle)])
        self.assertIn("<cycle>",preview_value(m))
        self.assertIn("bits",preview_value(1<<500_000))
        self.assertLessEqual(len(preview_value(["a"*100000 for _ in range(100)])),257)
        class Opaque:
            def __repr__(self): raise AssertionError("attempted arbitrary host repr")
        self.assertEqual(preview_value(Opaque()),"<opaque value>")

    def test_visible_local_shadowing(self):
        outer=Environment();outer.define("x",1);outer.define("y",3)
        inner=Environment(outer);inner.define("x",2)
        self.assertEqual(dict(visible_locals(inner)),{"x":2,"y":3})

    def test_tracing_parity_and_no_normal_dispatch_proxy(self):
        source="""fn compute(x)
    try
        return x * 2
    finally
        say "cleanup"
    end
end
say compute(21)
"""
        code=compile_source(source,optimize=False)
        normal=[]; traced=[]; trace=[]
        vm=VirtualMachine(output=normal.append)
        vm.execute_code(code)
        traced_vm=VirtualMachine(output=traced.append,trace_hook=lambda f,i:trace.append((f.code.name,f.ip,i.op)))
        traced_vm.execute_code(code)
        self.assertEqual(normal,traced)
        self.assertEqual(traced,["cleanup","42"])
        self.assertTrue(any(name=="compute" and op is OpCode.RETURN for name,ip,op in trace))
        # The code object is unchanged, and each observed instruction identity
        # is from the actual frame. Ordinary operation retains a real list.
        self.assertIs(type(code.instructions),list)
        vm.execute_code(code)
        self.assertEqual(normal,["cleanup","42","cleanup","42"])

    def test_api_streams_and_bounded_debugger_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"test.rvt";p.write_text("say 42\n")
            out=io.StringIO();err=io.StringIO()
            status=debug_file(str(p),commands=io.StringIO("x"*4097+"\n"),output=out,diagnostics=err)
            self.assertEqual(status,2)
            self.assertEqual(out.getvalue(),"")
            self.assertIn("4096",err.getvalue())


if __name__=="__main__":
    unittest.main()
