"""Protocol and in-memory analysis tests for the Rivet language server."""
import io
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

from rivet.errors import SourceSpan
from rivet.lsp import (
    MAX_MESSAGE, MAX_SOURCE, FrameError, Server, _range,
    analyze, read_message, write_message,
)


URI = "file:///not-a-real-path/editor.rvt"


def request(i, method, params=None):
    return {"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}}


def notification(method, params=None):
    return {"jsonrpc": "2.0", "method": method, "params": params or {}}


def frame(*messages):
    stream = io.BytesIO()
    for msg in messages:
        write_message(stream, msg)
    return stream.getvalue()


def decode(data):
    stream = io.BytesIO(data)
    result = []
    while True:
        body = read_message(stream)
        if body is None:
            return result
        result.append(json.loads(body))


def open_doc(source, mode="rivet-native", version=1, uri=URI):
    return notification("textDocument/didOpen", {
        "textDocument": {"uri": uri, "languageId": mode, "version": version, "text": source}})


def change(source, version, uri=URI):
    return notification("textDocument/didChange", {
        "textDocument": {"uri": uri, "version": version},
        "contentChanges": [{"text": source}]})


def diagnostics(messages):
    return [m["params"] for m in messages if m.get("method") == "textDocument/publishDiagnostics"]


class AnalysisTests(unittest.TestCase):
    def test_legacy_and_native_modes_are_distinct(self):
        source = "let x:i64=1\nsay x\n"
        self.assertTrue(analyze(source, "legacy", URI)[0])
        self.assertEqual(analyze(source, "native", URI)[0], [])
        error, _ = analyze("let x:i64=true\n", "native", URI)
        self.assertTrue(error)
        self.assertEqual(error[0]["severity"], 1)
        self.assertIn("i64", error[0]["message"])
        self.assertEqual(analyze("say 1+2\n", "legacy", URI)[0], [])

    def test_import_does_not_link_or_read(self):
        source = 'import "../../outside.rvt" as outside\nsay 1\n'
        with patch("rivet.lsp.emit_c", side_effect=AssertionError("should not emit or link")) as emit:
            error, _ = analyze(source, "native", URI)
            emit.assert_not_called()
        self.assertEqual(error[0]["code"], "ModuleResolutionDisabled")
        self.assertEqual(error[0]["severity"], 3)

    def test_no_program_execution(self):
        source = 'let p=bytes_from("should-never-exist.txt")\nlet b=bytes_from("x")\nsay write_file_new(&p,&b)\n'
        with patch("subprocess.run", side_effect=AssertionError("must not execute")), \
                patch("builtins.open", side_effect=AssertionError("must not open")):
            error, _ = analyze(source, "native", URI)
        self.assertEqual(error, [])

    def test_utf16_diagnostic_positions(self):
        self.assertEqual(_range("😀abc\r\n", SourceSpan(line=1, col=2, end_col=3)),
                         {"start": {"line": 0, "character": 2},
                          "end": {"line": 0, "character": 3}})
        error, _ = analyze('say "😀"; let = 2\n', "legacy", URI)
        self.assertEqual(error[0]["range"]["start"]["character"], 14)

    def test_symbols_for_real_declarations(self):
        source = "enum Mode\n A\n B\nend\nstruct R\n field x:i64\nend\nfn f[T](x:T):T\n return x\nend\nlet item=R(1)\n"
        error, symbols = analyze(source, "native", URI)
        self.assertEqual(error, [])
        self.assertEqual([(s["name"], s["kind"]) for s in symbols],
                         [("Mode", 10), ("R", 23), ("f", 12), ("item", 13)])
        self.assertEqual(symbols[0]["location"]["range"]["start"]["character"], 5)

    def test_limits_fail_closed(self):
        self.assertIn("64 KiB", analyze("a" * (MAX_SOURCE + 1), "legacy", URI)[0][0]["message"])
        self.assertIn("token limit", analyze("say 1\n" * 3000, "legacy", URI)[0][0]["message"])


class ProtocolTests(unittest.TestCase):
    def test_real_stdio_roundtrip(self):
        messages = [
            request(1, "initialize", {"initializationOptions": {"mode": "native"}}),
            notification("initialized"),
            open_doc("let x:i64=true\n"),
            change("fn square(x:i64):i64\n return x*x\nend\nlet n=4\n", 2),
            request(2, "textDocument/documentSymbol", {"textDocument": {"uri": URI}}),
            notification("textDocument/didClose", {"textDocument": {"uri": URI}}),
            request(3, "shutdown"),
            notification("exit"),
        ]
        run = subprocess.run([sys.executable, "-B", "-m", "rivet.lsp"],
                             input=frame(*messages), capture_output=True, timeout=15)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stderr, b"")
        output = decode(run.stdout)
        self.assertEqual(output[0]["result"]["capabilities"]["textDocumentSync"]["change"], 1)
        updates = diagnostics(output)
        self.assertEqual(updates[0]["version"], 1)
        self.assertTrue(updates[0]["diagnostics"])
        self.assertEqual(updates[1]["version"], 2)
        self.assertEqual(updates[1]["diagnostics"], [])
        self.assertEqual(updates[-1]["diagnostics"], [])
        symbol_reply = next(msg for msg in output if msg.get("id") == 2)
        self.assertEqual([s["name"] for s in symbol_reply["result"]], ["square", "n"])
        self.assertIsNone(next(msg for msg in output if msg.get("id") == 3)["result"])

    def test_stale_and_partial_edits_ignored_and_large_recovers(self):
        out = io.BytesIO()
        server = Server(out)
        for msg in [
            request(1, "initialize"), open_doc("say 1\n", "rivet-legacy"),
            change("say 2\n", 1),
            notification("textDocument/didChange", {
                "textDocument": {"uri": URI, "version": 2},
                "contentChanges": [{"range": {}, "text": "invalid"}]}),
            change("x" * (MAX_SOURCE + 1), 3),
            change("say 3\n", 4),
        ]:
            server.handle(msg)
        updates = diagnostics(decode(out.getvalue()))
        self.assertEqual([item["version"] for item in updates], [1, 3, 4])
        self.assertIn("64 KiB", updates[1]["diagnostics"][0]["message"])
        self.assertEqual(updates[2]["diagnostics"], [])

    def test_init_lifecycle_and_invalid_method(self):
        out = io.BytesIO()
        server = Server(out)
        for msg in [
            request(1, "textDocument/documentSymbol"),
            request(2, "initialize", {"initializationOptions": {"mode": "bad"}}),
            request(3, "initialize"), request(4, "unknown"),
            request(5, "shutdown"), request(6, "unknown"), notification("exit"),
        ]:
            server.handle(msg)
        replies = decode(out.getvalue())
        self.assertEqual([r["error"]["code"] for r in replies if "error" in r],
                         [-32002, -32602, -32601, -32600])
        self.assertEqual(server.exit_code, 0)
        other = Server(io.BytesIO())
        other.handle(notification("exit"))
        self.assertEqual(other.exit_code, 1)

    def test_bad_framing_and_parse_error(self):
        for data in [b"Content-Length: 0\r\n\r\n",
                     f"Content-Length: {MAX_MESSAGE+1}\r\n\r\n".encode(),
                     b"Content-Length: 10\r\nContent-Length: 10\r\n\r\n",
                     b"Content-Length: 4\r\n\r\n{}",
                     b"x" * 5000 + b"\r\n"]:
            with self.subTest(data=data[:24]), self.assertRaises(FrameError):
                read_message(io.BytesIO(data))
        out = io.BytesIO()
        server = Server(out)
        error_data = b"Content-Length: 1\r\n\r\n{" + frame(request(1, "initialize"),
                             request(2, "shutdown"), notification("exit"))
        self.assertEqual(server.run(io.BytesIO(error_data)), 0)
        self.assertEqual(decode(out.getvalue())[0]["error"]["code"], -32700)


if __name__ == "__main__":
    unittest.main()
