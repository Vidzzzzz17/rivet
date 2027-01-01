"""Strict numeric IPv6 TCP exchange/listening on real loopback sockets."""
from pathlib import Path
import errno
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from rivet.native import build_native, emit_c


CC = next((c for c in ("clang", "gcc", "cc") if shutil.which(c)), None)
HANDLER = """fn reverse_bytes(request:&bytes, reply:&mut bytes):bool
    resize(&mut reply,len(request))
    for i in 0..len(request)
        reply[i]=request[len(request)-1-i]
    end
    return true
end
"""
HOST = 'let host=bytes_from("::1")\n'
REQUEST = 'let request=bytes_from("ping")\nlet reply=bytes_from("keep")\n'


def loopback():
    sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    try:
        sock.bind(("::1", 0))
        return sock
    except BaseException:
        sock.close()
        raise


def connect(port, process, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AssertionError("IPv6 server exited before accepting")
        sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        sock.settimeout(.25)
        try:
            sock.connect(("::1", port))
            sock.settimeout(4)
            return sock
        except (ConnectionRefusedError, TimeoutError):
            sock.close()
            time.sleep(.025)
        except BaseException:
            sock.close()
            raise
    raise AssertionError("IPv6 server did not listen")


def exchange(port, process, payload, *, permit_reset=False):
    with connect(port, process) as peer:
        try:
            for start in range(0, len(payload), 257):
                peer.sendall(payload[start:start + 257])
            peer.shutdown(socket.SHUT_WR)
            data = bytearray()
            while True:
                block = peer.recv(8192)
                if not block:
                    return bytes(data)
                data += block
        except OSError as exc:
            # An intentionally rejected oversized request may close before
            # the peer's half-close (including Winsock WSAENOTCONN).
            allowed = exc.errno in {errno.ENOTCONN, errno.ECONNRESET,
                                    errno.EPIPE, errno.ECONNABORTED} or getattr(exc,"winerror",None) in {10057,10054,10053}
            if not permit_reset or not allowed:
                raise
            return b""


@unittest.skipUnless(CC, "C compiler required")
class NativeIPv6Validation(unittest.TestCase):
    def test_malformed_non_numeric_scoped_mapped_and_embedded_nul(self):
        addresses = ("", "localhost", "[::1]", "::1%1", "::1%lo", ":::1", "2001::db8::1",
                     "1:2:3:4:5:6:7:8:9", "12345::1", "gggg::1", "fe80::1 ",
                     "::ffff:127.0.0.1", "0:0:0:0:0:ffff:7f00:1", "::" + "a" * 45,
                     "127.0.0.256", "127.0.0.1:80")
        source = HANDLER + REQUEST
        for index, address in enumerate(addresses):
            source += f"""let a{index}=bytes_from("{address}")
say tcp_exchange(&a{index},12345,&request,&mut reply,4,25)==NetStatus.InvalidAddress
say tcp_serve(&a{index},12345,reverse_bytes,1,4,4,25)==ServerStatus.InvalidAddress
"""
        source += """let nul=buffer(4)
nul[0]=u8(58)
nul[1]=u8(58)
nul[2]=u8(49)
nul[3]=u8(0)
say tcp_exchange(&nul,12345,&request,&mut reply,4,25)==NetStatus.InvalidAddress
say tcp_serve(&nul,12345,reverse_bytes,1,4,4,25)==ServerStatus.InvalidAddress
say_utf8(&reply)
"""
        with tempfile.TemporaryDirectory() as tmp:
            executable = Path(tmp) / ("bad.exe" if os.name == "nt" else "bad")
            build_native(source, executable, compiler=CC)
            p = subprocess.run([str(executable)], capture_output=True, timeout=8)
            self.assertEqual((p.returncode, p.stdout.splitlines(), p.stderr),
                             (0, [b"true"] * (2 * (len(addresses) + 1)) + [b"keep"], b""))


@unittest.skipUnless(CC and socket.has_ipv6, "C compiler and IPv6 required")
class NativeIPv6Execution(unittest.TestCase):
    def setUp(self):
        # Some OS environments disable IPv6. Report a skip, not a false pass.
        try:
            with loopback():
                pass
        except OSError as error:
            self.skipTest(f"IPv6 loopback unavailable: {error}")

    def compile(self, source, root, name="app", sanitized=False):
        executable = root / (name + (".exe" if os.name == "nt" else ""))
        if sanitized:
            c = root / (name + ".c")
            c.write_text(emit_c(source), encoding="utf-8")
            subprocess.run([CC, "-std=c11", "-O1", "-ffp-contract=off",
                            "-fsanitize=undefined,float-cast-overflow", "-fno-sanitize-recover=all",
                            "-DRIVET_TRACK_HEAP", str(c), "-o", str(executable)],
                           check=True, timeout=120, capture_output=True)
        else:
            build_native(source, executable, compiler=CC)
        return executable

    def client(self, host, payload, limit, status, *, delay=0, sanitized=False):
        with loopback() as listener, tempfile.TemporaryDirectory() as tmp:
            listener.listen(1)
            listener.settimeout(8)
            port = listener.getsockname()[1]
            source = f'let host=bytes_from("{host}")\n' + REQUEST + f"""
say tcp_exchange(&host,{port},&request,&mut reply,{limit},{400 if delay else 4000})==NetStatus.{status}
say len(reply)
for i in 0..len(reply)
    say i64(reply[i])
end
"""
            exe = self.compile(source, Path(tmp), sanitized=sanitized)
            observed, errors = [], []
            def serve():
                try:
                    with listener.accept()[0] as peer:
                        peer.settimeout(5)
                        data = bytearray()
                        while True:
                            chunk = peer.recv(8192)
                            if not chunk:
                                break
                            data += chunk
                        observed.append(bytes(data))
                        if delay:
                            time.sleep(delay)
                        try:
                            peer.sendall(payload)
                        except (ConnectionResetError, BrokenPipeError):
                            if status == "Ok":
                                raise
                except Exception as error:
                    errors.append(error)
            worker = threading.Thread(target=serve, daemon=True)
            worker.start()
            p = subprocess.run([str(exe)], capture_output=True, timeout=8)
            worker.join(8)
            self.assertFalse(worker.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(observed, [b"ping"])
            self.assertEqual((p.returncode, p.stderr), (0, b""))
            data = payload if status == "Ok" else b"keep"
            self.assertEqual(p.stdout.splitlines(), [b"true", str(len(data)).encode()] +
                             [str(value).encode() for value in data])

    def server(self, source, port, root, callback, sanitized=False):
        exe = self.compile(source, root, name="server", sanitized=sanitized)
        with subprocess.Popen([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                callback(proc)
                out, err = proc.communicate(timeout=12)
                self.assertEqual((proc.returncode, out.splitlines(), err), (0, [b"true"], b""))
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()

    def test_ipv6_client_compressed_expanded_binary_and_empty(self):
        self.client("::1", b"\x00\xffABC", 5, "Ok")
        self.client("0:0:0:0:0:0:0:1", b"", 0, "Ok")

    def test_ipv6_client_recoverable_size_timeout_preserve_reply(self):
        self.client("::1", b"oversize", 3, "TooLarge")
        self.client("::1", b"late", 8, "Timeout", delay=.75)

    def test_ipv6_native_server_and_native_client(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with loopback() as sock:
                port = sock.getsockname()[1]
            client = self.compile(HOST + REQUEST + f"""
say tcp_exchange(&host,{port},&request,&mut reply,16,5000)==NetStatus.Ok
say_utf8(&reply)
""", root, name="client")
            source = HANDLER + HOST + f"say tcp_serve(&host,{port},reverse_bytes,3,65536,65536,8000)==ServerStatus.Ok\n"
            binary = bytes(range(256)) * 256
            def interact(proc):
                self.assertEqual(exchange(port, proc, binary), binary[::-1])
                self.assertEqual(exchange(port, proc, b""), b"")
                p = subprocess.run([str(client)], capture_output=True, timeout=7)
                self.assertEqual((p.returncode, p.stdout.splitlines(), p.stderr),
                                 (0, [b"true", b"gnip"], b""))
            self.server(source, port, root, interact)

    def test_ipv6_server_limit_and_bind_collision(self):
        with tempfile.TemporaryDirectory() as tmp, loopback() as occupied:
            occupied.listen(1)
            port_occupied = occupied.getsockname()[1]
            with loopback() as sock:
                port = sock.getsockname()[1]
            source = HANDLER + HOST + f"""let status=tcp_serve(&host,{port_occupied},reverse_bytes,1,8,8,100)
if status!=ServerStatus.BindError
    exit_status(2)
end
say tcp_serve(&host,{port},reverse_bytes,1,3,8,5000)==ServerStatus.TooLarge
"""
            def interact(proc):
                self.assertEqual(exchange(port, proc, b"abcd", permit_reset=True), b"")
            self.server(source, port, Path(tmp), interact)

    def test_ipv6_server_deadline_and_rebind(self):
        with tempfile.TemporaryDirectory() as tmp:
            with loopback() as sock:
                port = sock.getsockname()[1]
            source = HANDLER + HOST + f"""
say tcp_serve(&host,{port},reverse_bytes,1,8,8,100)==ServerStatus.Timeout
say tcp_serve(&host,{port},reverse_bytes,1,8,8,100)==ServerStatus.Timeout
"""
            p = subprocess.run([str(self.compile(source, Path(tmp)))], capture_output=True, timeout=4)
            self.assertEqual((p.returncode, p.stdout.splitlines(), p.stderr), (0, [b"true", b"true"], b""))

    def test_ipv6_closed_port_preserves_reply(self):
        with tempfile.TemporaryDirectory() as tmp, loopback() as unavailable:
            port = unavailable.getsockname()[1]
            source = HOST + REQUEST + f"""
say tcp_exchange(&host,{port},&request,&mut reply,16,5000)==NetStatus.ConnectError
say_utf8(&reply)
"""
            exe = self.compile(source, Path(tmp))
            # A genuinely closed local port, rather than a bound non-listening
            # socket that may silently drop SYN packets on Windows.
            unavailable.close()
            p = subprocess.run([str(exe)], capture_output=True, timeout=8)
            self.assertEqual((p.returncode, p.stdout.splitlines(), p.stderr),
                             (0, [b"true", b"keep"], b""))

    def test_ipv6_server_partial_read_deadline(self):
        with tempfile.TemporaryDirectory() as tmp:
            with loopback() as sock:
                port = sock.getsockname()[1]
            source = HANDLER + HOST + f"say tcp_serve(&host,{port},reverse_bytes,1,8,8,700)==ServerStatus.Timeout\n"
            def interact(proc):
                with connect(port, proc) as peer:
                    peer.sendall(b"x")
                    # Deliberately omit half-close. Listener must not wait
                    # forever for the rest of the request.
                    started = time.monotonic()
                    try:
                        self.assertEqual(peer.recv(1), b"")
                    except ConnectionResetError:
                        pass
                    self.assertLess(time.monotonic() - started, 3.0)
            self.server(source, port, Path(tmp), interact)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux native sanitizer check")
    def test_ipv6_sanitized_native_client_and_server(self):
        self.client("::1", b"\x00\x80", 2, "Ok", sanitized=True)
        self.client("::1", b"oversize", 2, "TooLarge", sanitized=True)
        with tempfile.TemporaryDirectory() as tmp:
            with loopback() as sock:
                port = sock.getsockname()[1]
            source = HANDLER + HOST + f"say tcp_serve(&host,{port},reverse_bytes,1,3,3,4000)==ServerStatus.TooLarge\n"
            self.server(source, port, Path(tmp), lambda proc: self.assertEqual(
                exchange(port, proc, b"oversize", permit_reset=True), b""), sanitized=True)


if __name__ == "__main__":
    unittest.main()
