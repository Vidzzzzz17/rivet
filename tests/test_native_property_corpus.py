"""Bounded seeded native differential tests; Python is the independent oracle."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from native_property_corpus import PRELUDE, corpus, digest, expected_line, wrap
from rivet.errors import RivetError
from rivet.native import build_native, emit_c, _windows_argv_flags

CC = next((name for name in ("clang", "gcc", "cc") if shutil.which(name)), None)
CASES = tuple(corpus())
SUCCESS = tuple(case for case in CASES if not case.error)
TRAPS = tuple(case for case in CASES if case.error and not case.rejected)
REJECTION = tuple(case for case in CASES if case.rejected)
FINGERPRINT = "003f3cee18cad51fb5e11cfda1d998fe5734bf82eee629af6e5dd706d3270258"


def replay(case):
    return (f"Case {case.identity}; "
            f"python tests/native_property_corpus.py --case {case.identity} > repro.rvt\n"
            f"Expected output={case.expected!r}, error={case.error!r}\n{case.source()}")


def success_source(cases):
    return PRELUDE + "".join(f'say "@case:{case.identity}"\n' + wrap(case.body) for case in cases)


def trap_dispatch(cases):
    # One executable for the bounded trap corpus; each subprocess executes one
    # selected body. All input arguments are harness-owned decimal case indices.
    head = PRELUDE + """let arg=arg_bytes(0)
let choice=0
for digit in 0..len(arg)
    choice=choice*10+i64(arg[digit])-48
end
"""
    for i, case in enumerate(cases):
        head += f"if choice=={i}\n" + "".join("    " + line + "\n" for line in case.body.splitlines()) + "end\n"
    return head + 'say "TRAP CORPUS DID NOT TRAP"\n'


class NativeCorpusStaticTests(unittest.TestCase):
    def test_corpus_identity_and_bounds(self):
        self.assertEqual(digest(CASES), FINGERPRINT)
        self.assertEqual((len(SUCCESS), len(TRAPS), len(REJECTION)), (248, 68, 108))
        self.assertEqual(len({case.identity for case in CASES}), len(CASES))
        self.assertLessEqual(max(len(case.body) for case in CASES), 15000)
        self.assertEqual(digest(corpus()), FINGERPRINT)

    def test_all_generated_alias_and_move_violations_rejected(self):
        for case in REJECTION:
            with self.subTest(case=case.identity):
                with self.assertRaisesRegex(RivetError, case.error, msg=replay(case)):
                    emit_c(case.source(), filename=case.identity + ".rvt")


@unittest.skipUnless(CC, "C compiler required for executable differential corpus")
class NativeCorpusExecution(unittest.TestCase):
    def build(self, source, root, name, mode):
        executable = root / (name + (".exe" if os.name == "nt" else ""))
        if mode == "optimized":
            # Exercise the real compiler API, default safety checks, optimized
            # native executable publication.
            build_native(source, executable, compiler=CC, opt_level="3", filename=name + ".rvt")
        else:
            c = root / (name + ".c")
            generated = emit_c(source, filename=name + ".rvt")
            c.write_text(generated, encoding="utf-8")
            flags = ["-std=c11", "-O0", "-ffp-contract=off", "-DRIVET_TRACK_HEAP"]
            if sys.platform.startswith("linux"):
                flags += ["-fsanitize=undefined,float-cast-overflow", "-fno-sanitize-recover=all"]
            subprocess.run([CC, *flags, *_windows_argv_flags(CC, generated), str(c), "-o", str(executable)], check=True,
                           capture_output=True, timeout=120)
        return executable

    def isolated_compile_failure(self, cases, error):
        # A batch is efficient on successful runs. If a parser/checker fails,
        # try its individually replayable cases to identify one minimal case.
        for case in cases:
            try:
                emit_c(case.source(), filename=case.identity + ".rvt")
            except RivetError as isolated:
                self.fail(f"Batch compilation failed: {error}\nIsolated failure: {isolated}\n{replay(case)}")
        if isinstance(error, subprocess.CalledProcessError):
            error = (str(error) + "\n" + (error.stderr or b"").decode("utf-8", "replace")[:4000])
        self.fail(f"Batch compilation failed: {error}\nCases: {', '.join(c.identity for c in cases)}. "
                  "Replay any exact source using tests/native_property_corpus.py --case ID.")

    def assert_batch(self, result, cases, mode):
        lines = result.stdout.splitlines()
        offset = 0
        for case in cases:
            expected = [f"@case:{case.identity}".encode()] + [expected_line(v) for v in case.expected]
            actual = lines[offset:offset + len(expected)]
            self.assertEqual(actual, expected,
                             f"Mode={mode}; returncode={result.returncode}; stderr={result.stderr!r}\n{replay(case)}")
            offset += len(expected)
        self.assertEqual(lines[offset:], [], "Unexpected trailing output")
        self.assertEqual((result.returncode, result.stderr), (0, b""), f"{mode}: {result.stderr!r}")

    def test_seeded_success_oracle_at_o0_and_o3(self):
        # Bound source size and memory: 16 independent lexical cases per build.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for mode in ("instrumented", "optimized"):
                for index in range(0, len(SUCCESS), 16):
                    batch = SUCCESS[index:index + 16]
                    name = f"{mode}_{index}"
                    with self.subTest(mode=mode, batch=index // 16):
                        try:
                            executable = self.build(success_source(batch), root, name, mode)
                        except (RivetError, subprocess.CalledProcessError) as error:
                            self.isolated_compile_failure(batch, error)
                        result = subprocess.run([str(executable)], capture_output=True, timeout=20)
                        self.assert_batch(result, batch, mode)

    def test_each_seeded_runtime_trap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for mode in ("instrumented", "optimized"):
                try:
                    executable = self.build(trap_dispatch(TRAPS), root, "traps_" + mode, mode)
                except (RivetError, subprocess.CalledProcessError) as error:
                    self.isolated_compile_failure(TRAPS, error)
                for i, case in enumerate(TRAPS):
                    with self.subTest(mode=mode, case=case.identity):
                        result = subprocess.run([str(executable), str(i)], capture_output=True, timeout=5)
                        details = f"Mode={mode}; stderr={result.stderr!r}\n{replay(case)}"
                        self.assertEqual(result.returncode, 1, details)
                        self.assertEqual(result.stdout, b"", details)
                        self.assertIn(case.error.encode(), result.stderr, details)
                        self.assertIn(b"Rivet native:", result.stderr, details)
                        self.assertNotIn(b"runtime error:", result.stderr, details)


if __name__ == "__main__":
    unittest.main()
