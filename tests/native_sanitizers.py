"""Run generated native programs under GCC/Clang undefined-behavior sanitizer."""
from pathlib import Path
import subprocess
import tempfile
import socket
import threading

from rivet.native import emit_c


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def run(name, source, data=b"", *, filename="<native>", module_root=None, args=(), cwd=None, link_c=()):
            c = root / (name + ".c")
            executable = root / name
            c.write_text(emit_c(source, filename=filename, module_root=module_root), encoding="utf-8")
            subprocess.run(["cc", "-std=c11", "-O1", "-pthread", "-fsanitize=undefined,float-cast-overflow", "-ffp-contract=off",
                            "-fno-sanitize-recover=all", "-DRIVET_TRACK_HEAP", str(c), *map(str,link_c), "-o", str(executable), "-lm"],
                           check=True, timeout=120)
            return subprocess.run([str(executable), *args], input=data, cwd=cwd, capture_output=True, timeout=10)

        cases = [
            ("reference_returns", b"", b"42\n42\n9\n"),
            ("disjoint_borrows", b"", b"34\n43\n56\n31\n25\n"),
            ("static_traits", b"", b"42\n18\n"),
            ("generic_bounds", b"", b"42\n5\ntrue\n7\n9\n"),
            ("explicit_lifetimes", b"", b"20\n42\n42\n2\n"),
            ("borrowed_returns", b"", b"3\n20\n42\n42\n30\n"),
            ("math", b"", b"5\n9\n-3\n-3\n10\n-8\n10\n0\ntrue\n"),
            ("numerics", b"", b"3\n4.5\n20.25\n-4\n0.125\ntrue\n"),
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
            ("data_generics", b"", b"7\n42\n42\ntrue\n255\n"),
            ("vectors", b"", b"100\n42\n43\n4951\n7\n0\n4\n"),
            ("bulk_vectors", b"", b"10\n3\n31\n4\n27\n5\n27\n"),
            ("views", b"", b"2\n20\n10\n27\n27\n42\n4\naZc\n8\n"),
            ("projected_borrows", b"", b"hello world\n42\n11\nHello world\n42\n"),
            ("owned_nominal_vectors", b"", b"0\n4096\n0\ntrue\n"),
            ("owned_enums", b"", b"42\nhello\n0\n"),
            ("owned_records", b"", b"5\n8\nHello\n"),
            ("nested_vectors", b"", b"2\nworld\n0\n42\n"),
            ("view_params", b"", b"25\n25\n10\n32\n32\n4\n98\n"),
        ]
        for name, data, expected in cases:
            source = Path(f"examples/systems/{name}.rvt").read_text(encoding="utf-8")
            result = run(name, source, data)
            if result.returncode or result.stdout != expected or result.stderr:
                raise RuntimeError(f"{name}: wrong output or sanitizer error: {result.stderr!r}")
            print(f"{name}: UBSan passed ({len(result.stdout)} output bytes)")

        ffi_root = Path("examples/systems")
        foreign = run("foreign_scalar", (ffi_root/"foreign_scalar.rvt").read_text(encoding="utf-8"),
                      link_c=(ffi_root/"foreign_scalar.c",))
        if foreign.returncode or foreign.stdout != b"42\n5\ntrue\n7\n" or foreign.stderr:
            raise RuntimeError(f"foreign adapter sanitizer failure: {foreign.stderr!r}")
        invalid_c = root/"invalid_adapter.c"
        invalid_c.write_text("#include <stdint.h>\nuint8_t rivet_ffi_bad(void){return 2;}\n",encoding="utf-8")
        invalid = run("foreign_invalid_bool","extern fn bad():bool as rivet_ffi_bad\nsay bad()\n",link_c=(invalid_c,))
        if invalid.returncode != 1 or invalid.stdout or b"invalid foreign boolean result" not in invalid.stderr or b"runtime error:" in invalid.stderr:
            raise RuntimeError(f"foreign boolean guard sanitizer failure: {invalid.stderr!r}")
        print("foreign scalar C adapter and invalid boolean result: UBSan passed")

        for name, source, diagnostic in (
            ("math_sqrt_domain", "say f64_sqrt(-1.0)\n", b"f64_sqrt domain"),
            ("math_log_domain", "say f64_log(-0.0)\n", b"f64_log domain"),
            ("math_pow_domain", "say f64_pow(-2.0,0.5)\n", b"f64_pow domain"),
            ("math_exp_overflow", "say f64_exp(1000.0)\n", b"non-finite floating-point result"),
            ("f64_cast_upper", "say i64(9223372036854775808.0)\n", b"floating-point conversion out of i64 range"),
            ("f64_cast_lower", "say i64(-1e30)\n", b"floating-point conversion out of i64 range"),
            ("f64_div_zero", "say 1.0/-0.0\n", b"floating-point division by zero"),
            ("f64_overflow", "say 1e308*2.0\n", b"non-finite floating-point result"),
        ):
            result=run(name,source)
            if (result.returncode!=1 or result.stdout or diagnostic not in result.stderr
                    or b"runtime error:" in result.stderr):
                raise RuntimeError(f"{name}: sanitizer or numeric trap mismatch: {result.stderr!r}")
        print("f64 overflow, division, signed conversion bounds: checked traps precede UB")

        trait_entry=Path("examples/systems/trait_project/main.rvt").resolve()
        result=run("module_traits",trait_entry.read_text(encoding="utf-8"),
                   filename=str(trait_entry),module_root=trait_entry.parent)
        if result.returncode or result.stdout!=b"42\n42\n21\n" or result.stderr:
            raise RuntimeError(f"module trait sanitizer failure: {result.stderr!r}")
        print("Linked static traits: UBSan passed")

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
        stream_data=(bytes(range(256))*1025)+b"tail"
        (root/"stream-in.bin").write_bytes(stream_data)
        stream_source=Path("examples/systems/stream_copy.rvt").read_text(encoding="utf-8")
        stream_result=run("stream-copy",stream_source,args=("stream-in.bin","stream-out.bin"),cwd=root)
        if (stream_result.returncode or stream_result.stderr
                or stream_result.stdout!=str(len(stream_data)).encode()+b"\n"
                or (root/"stream-out.bin").read_bytes()!=stream_data):
            raise RuntimeError(f"persistent file resource sanitizer failure: {stream_result.stderr!r}")
        # Existing target is not overwritten; input handle must be dropped
        # even on the explicit early exit.
        rejected=run("stream-reject",stream_source,args=("stream-in.bin","stream-out.bin"),cwd=root)
        if rejected.returncode!=1 or rejected.stderr or (root/"stream-out.bin").read_bytes()!=stream_data:
            raise RuntimeError("persistent file resource overwrite/cleanup failure")
        print("Persistent file resources: byte-exact multi-chunk copy, cleanup and UBSan passed")


        recover = """let source=bytes_from("source.bin")
let data=bytes_from("keep")
say try_read_file(&source,&mut data,1)==FileStatus.TooLarge
say_utf8(&data)
say try_read_file(&source,&mut data,65536)==FileStatus.Ok
let target=bytes_from("recover-native.bin")
say try_write_file_new(&target,&data)==FileStatus.Ok
say try_write_file_new(&target,&data)==FileStatus.OutputCreate
"""
        result=run("recover_native",recover,cwd=root)
        if (result.returncode or result.stderr or result.stdout!=b"true\nkeep\ntrue\ntrue\ntrue\n"
                or (root/"recover-native.bin").read_bytes()!=sample):
            raise RuntimeError(f"recoverable read/write sanitizer failure: {result.stderr!r}")
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as server:
            server.bind(("127.0.0.1",0));server.listen()
            server.settimeout(10)
            port=server.getsockname()[1]
            seen=[]
            def serve():
                with server.accept()[0] as peer:
                    peer.settimeout(5)
                    data=b""
                    while True:
                        piece=peer.recv(1024)
                        if not piece:break
                        data+=piece
                    seen.append(data)
                    peer.sendall(b"pong")
            worker=threading.Thread(target=serve,daemon=True);worker.start()
            source=f"""let host=bytes_from("127.0.0.1")
let request=bytes_from("ping")
let response=bytes_from("keep")
say tcp_exchange(&host,{port},&request,&mut response,32,3000)==NetStatus.Ok
say_utf8(&response)
say tcp_exchange(&host,0,&request,&mut response,32,100)==NetStatus.InvalidPort
say_utf8(&response)
"""
            result=run("network",source)
            worker.join(10)
            if (worker.is_alive() or seen!=[b"ping"] or result.returncode or result.stderr
                    or result.stdout!=b"true\npong\ntrue\npong\n"):
                raise RuntimeError(f"native TCP sanitizer failure: {result.stderr!r}")
        print("recoverable file I/O and real loopback TCP: UBSan and heap balance passed")

        # The generated listener is exercised through a real socket, including
        # both a successful request and cleanup on an oversized request.
        from test_native_tcp_server import HANDLER, HOST, free_port, exchange
        for payload, limit, status, expected in (
            (bytes(range(256))*64, 16384, "Ok", (bytes(range(256))*64)[::-1]),
            (b"oversize", 3, "TooLarge", b""),
            (b"", 0, "Ok", b""),
        ):
            port = free_port()
            source = HANDLER+HOST+f"say tcp_serve(&host,{port},reverse_bytes,1,{limit},16384,5000)==ServerStatus.{status}\n"
            c = root / "listener.c"
            executable = root / "listener"
            c.write_text(emit_c(source), encoding="utf-8")
            subprocess.run(["cc", "-std=c11", "-O1", "-fsanitize=undefined,float-cast-overflow",
                            "-ffp-contract=off", "-fno-sanitize-recover=all", "-DRIVET_TRACK_HEAP",
                            str(c), "-o", str(executable)], check=True, timeout=120)
            with subprocess.Popen([str(executable)], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
                try:
                    try:
                        reply = exchange(port, proc, payload, oversized=status=="TooLarge")
                    except (ConnectionResetError, BrokenPipeError):
                        if status == "Ok": raise
                        reply = b""
                    out, err = proc.communicate(timeout=10)
                    if proc.returncode or out != b"true\n" or err or reply != expected:
                        raise RuntimeError(f"native server sanitizer failure: {err!r}")
                finally:
                    if proc.poll() is None:
                        proc.kill();proc.communicate()
        print("Native listening sockets: binary, empty and oversized requests passed UBSan and heap balance")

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
