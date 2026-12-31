"""Run generated native programs under GCC/Clang undefined-behavior sanitizer."""
from pathlib import Path
import subprocess
import tempfile

from rivet.native import emit_c


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def run(name, source, data=b"", *, filename="<native>", module_root=None, args=(), cwd=None):
            c = root / (name + ".c")
            executable = root / name
            c.write_text(emit_c(source, filename=filename, module_root=module_root), encoding="utf-8")
            subprocess.run(["cc", "-std=c11", "-O1", "-pthread", "-fsanitize=undefined",
                            "-fno-sanitize-recover=all", "-DRIVET_TRACK_HEAP", str(c), "-o", str(executable)],
                           check=True, timeout=120)
            return subprocess.run([str(executable), *args], input=data, cwd=cwd, capture_output=True, timeout=10)

        cases = [
            ("packet", b"", b"100\n189\n10\n99\n"),
            ("record", b"", b"1\n2\n0\n255\n"),
            ("byte_filter", bytes(range(256)) * 256, bytes(range(255, -1, -1)) * 256),
            ("borrows", b"", b"100\ntrue\n99\n189\n99\n"),
            ("heap", b"", b"130\n0\n65536\n8355840\n"),
            ("moves", b"", b"51\n2\n2\n2\n"),
            ("generics", b"", b"42\ntrue\n255\n12\ntrue\n7\n9\n9\n9\n11\n3\n"),
            ("strings", b"", "Hello\ncafé\n12\n72\ntrue\n5\n5\n".encode()+b"\0caf\xc3\xa9\0"),
            ("parallel", b"", b"55\n210\n1\n0\n-32768\n4294967294\n-3\n"),
            ("dynamic_text", b"", "true\nHello, दुनिया\n7\n0\n1\n".encode("utf-8")),
            ("payloads", b"", b"42\n-1\n0\nnegative length\n"),
        ]
        for name, data, expected in cases:
            source = Path(f"examples/systems/{name}.rvt").read_text(encoding="utf-8")
            result = run(name, source, data)
            if result.returncode or result.stdout != expected or result.stderr:
                raise RuntimeError(f"{name}: wrong output or sanitizer error: {result.stderr!r}")
            print(f"{name}: UBSan passed ({len(result.stdout)} output bytes)")

        entry = Path("examples/systems/project/main.rvt").resolve()
        result = run("project", entry.read_text(encoding="utf-8"),
                     filename=str(entry), module_root=entry.parent)
        if result.returncode or result.stdout != b"7\n45\n45\n" or result.stderr:
            raise RuntimeError(f"native project sanitizer failure: {result.stderr!r}")
        sample = bytes(range(256)) * 256
        (root / "source.bin").write_bytes(sample)
        source = Path("examples/systems/file_copy.rvt").read_text(encoding="utf-8")
        result = run("copy", source, args=("source.bin", "target.bin"), cwd=root)
        if (result.returncode or result.stdout != b"65536\n" or result.stderr
                or (root / "target.bin").read_bytes() != sample):
            raise RuntimeError(f"file copy sanitizer failure: {result.stderr!r}")
        print("project and 65,536-byte binary copy: UBSan and heap balance passed")

        cli = Path("examples/systems/copy_cli.rvt").read_text(encoding="utf-8")
        for name, args, code in [
            ("recover_ok", ("source.bin", "new.bin"), 0),
            ("recover_existing", ("source.bin", "target.bin"), 8),
            ("recover_missing", ("no-such-file.bin", "unused.bin"), 5),
            ("recover_bad_path", ("", "unused.bin"), 3),
            ("recover_usage", (), 2),
        ]:
            result = run(name, cli, args=args, cwd=root)
            expected = b"" if code == 2 else (str(code) + "\n").encode("ascii")
            if result.returncode != code or result.stdout != expected or result.stderr:
                raise RuntimeError(f"{name}: wrong status or sanitizer error: {result.stderr!r}")
        if (root / "new.bin").read_bytes() != sample or (root / "target.bin").read_bytes() != sample or (root / "unused.bin").exists():
            raise RuntimeError("recoverable copy changed an existing output or created an unexpected file")
        print("recoverable file statuses: UBSan and heap balance passed")

        failures = [
            ('let b=buffer(1)\nb[0]=u8(resize(&mut b,0))\n', b"index out of bounds"),
            ('fn f(n:i64):i64\nreturn f(n+1)\nend\nsay f(0)\n', b"call depth limit"),
            ('say "café"[0..4]\n', b"splits UTF-8"),
            ('let a=bytes_from("abc")\nlet b=buffer(1)\ncopy_into(&mut b,9223372036854775807,&a,0,0)\n', b"destination slice range"),
            ("let a = [1,2]\nsay a[-1]\n", b"array index out of bounds"),
            ("let a = [1,2]\na[2] = 4\n", b"array index out of bounds"),
            ("say shl(u8(128),1)\n", b"u8 overflow"),
            ("say idiv(-9223372036854775808,-1)\n", b"integer overflow"),
        ]
        for i, (source, expected) in enumerate(failures):
            result = run(f"fault_{i}", source)
            if (result.returncode != 1 or expected not in result.stderr
                    or b"runtime error:" in result.stderr):
                raise RuntimeError(f"fault {i}: {result.stderr!r}")
            print(f"fault {i}: checked trap, no UBSan error")


if __name__ == "__main__":
    main()
