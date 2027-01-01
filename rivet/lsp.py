"""Small, dependency-free Rivet LSP server (stdio only).

Editor buffers are analyzed in memory. The server never executes a Rivet
program, starts a compiler, or resolves an editor URI to a filesystem path.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Any, BinaryIO

from . import ast_nodes as a
from .errors import RivetError, SourceSpan
from .lexer import Lexer
from .native import emit_c
from .parser import Parser

MAX_MESSAGE = 512 * 1024
MAX_SOURCE = 64 * 1024
MAX_TOKENS = 8192
MAX_DOCS = 16
MAX_URI = 2048
MAX_SYMBOLS = 128
MODES = {"legacy", "native"}


class FrameError(Exception):
    pass


def read_message(stream: BinaryIO):
    """Read one bounded Content-Length-framed message or None on clean EOF."""
    headers = {}
    total = 0
    while True:
        line = stream.readline(4097)
        if not line:
            if total:
                raise FrameError("truncated header")
            return None
        total += len(line)
        if total > 4096 or not line.endswith(b"\r\n"):
            raise FrameError("invalid header")
        if line == b"\r\n":
            break
        try:
            key, value = line[:-2].decode("ascii").split(":", 1)
        except (UnicodeError, ValueError) as exc:
            raise FrameError("invalid header") from exc
        key = key.strip().lower()
        if not key or key in headers:
            raise FrameError("duplicate or empty header")
        headers[key] = value.strip()
        if len(headers) > 16:
            raise FrameError("too many headers")
    raw = headers.get("content-length", "")
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 7:
        raise FrameError("invalid Content-Length")
    size = int(raw)
    if not 1 <= size <= MAX_MESSAGE:
        raise FrameError("message exceeds size limit")
    body = stream.read(size)
    if len(body) != size:
        raise FrameError("truncated body")
    return body


def write_message(stream: BinaryIO, value: dict) -> None:
    body = json.dumps(value, ensure_ascii=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")
    stream.write(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii"))
    stream.write(body)
    stream.flush()


def _utf16_count(value: str) -> int:
    return len(value.encode("utf-16-le", errors="surrogatepass")) // 2


def _range(source: str, span: SourceSpan | None) -> dict:
    lines = source.split("\n")
    number = min(max((span.line if span else 1) - 1, 0), len(lines) - 1)
    line = lines[number].rstrip("\r")
    start = min(max((span.col if span else 1) - 1, 0), len(line))
    end = min(max((span.end_col if span else 1) - 1, start + 1), len(line))
    return {
        "start": {"line": number, "character": _utf16_count(line[:start])},
        "end": {"line": number, "character": _utf16_count(line[:end])},
    }


def _diagnostic(source: str, message: str, span: SourceSpan | None = None,
                *, severity: int = 1, code: str = "Limits") -> dict:
    return {"range": _range(source, span), "severity": severity,
            "source": "rivet", "code": code, "message": message[:1000]}


@dataclass
class Document:
    mode: str
    version: int
    symbols: list


def analyze(source: str, mode: str, uri: str) -> tuple[list, list]:
    """Parse in memory and check native single-file programs.

    Legacy diagnostics are syntax-only: the legacy advisory evaluator can
    perform unbounded constant folding, so it is not run on editor input.
    """
    try:
        if len(source.encode("utf-8")) > MAX_SOURCE:
            return [_diagnostic("", "Editor document exceeds the 64 KiB analysis limit.")], []
    except UnicodeError:
        return [_diagnostic("", "Invalid Unicode in editor document.")], []
    try:
        tokens = Lexer(source, "<editor>").tokenize()
        if len(tokens) > MAX_TOKENS:
            return [_diagnostic("", "Editor document exceeds the token limit.")], []
        program = Parser(tokens, source, "<editor>", native_types=(mode == "native")).parse()
    except RivetError as exc:
        return [_diagnostic(source, exc.message, exc.span, code=exc.kind)], []
    except (RecursionError, ValueError, OverflowError):
        return [_diagnostic("", "Editor document exceeds parser limits.")], []
    except Exception:
        return [_diagnostic("", "Parser analysis unavailable for this buffer.")], []

    # The declaration keyword and next token identify the actual name span.
    by_position = {(t.span.line, t.span.col): i for i, t in enumerate(tokens)}
    kinds = ((a.FnStmt, 12), (a.StructStmt, 23), (a.EnumStmt, 10), (a.TraitStmt, 11), (a.LetStmt, 13))
    symbols = []
    for stmt in program.statements:
        if isinstance(stmt, a.SplitLetStmt):
            i = by_position.get((stmt.span.line, stmt.span.col), -1)
            for offset, name in ((1, stmt.left), (3, stmt.right)):
                if len(symbols) >= MAX_SYMBOLS:
                    break
                span = stmt.span
                if i >= 0 and i + offset < len(tokens) and tokens[i + offset].lexeme == name:
                    span = tokens[i + offset].span
                symbols.append({"name": name[:256], "kind": 13,
                                "location": {"uri": uri, "range": _range(source, span)}})
        for cls, kind in kinds:
            if isinstance(stmt, cls):
                i = by_position.get((stmt.span.line, stmt.span.col), -1)
                span = stmt.span
                if 0 <= i < len(tokens) - 1 and tokens[i + 1].lexeme == stmt.name:
                    span = tokens[i + 1].span
                elif isinstance(stmt, a.FnStmt) and stmt.foreign_symbol is not None and 0 <= i < len(tokens) - 2 and tokens[i + 2].lexeme == stmt.name:
                    span = tokens[i + 2].span
                symbols.append({
                    "name": stmt.name[:256], "kind": kind,
                    "location": {"uri": uri, "range": _range(source, span)},
                })
                break
        if len(symbols) >= MAX_SYMBOLS:
            break

    if mode == "native":
        imports = [s for s in program.statements if isinstance(s, (a.ImportStmt, a.FromImportStmt))]
        if imports:
            return [_diagnostic(source,
                "Native module imports are syntax-checked only in the editor; run native-check with the project root.",
                imports[0].span, severity=3, code="ModuleResolutionDisabled")], symbols
        try:
            # No module root is supplied, so emit_c cannot resolve modules.
            # C text is discarded and no external compiler is invoked.
            emit_c(source, filename="<editor>")
        except RivetError as exc:
            return [_diagnostic(source, exc.message, exc.span, code=exc.kind)], symbols
        except (RecursionError, ValueError, OverflowError):
            return [_diagnostic("", "Editor document exceeds native analysis limits.")], symbols
        except Exception:
            return [_diagnostic("", "Native analysis unavailable for this buffer.")], symbols
    return [], symbols


def _uri(value: Any) -> bool:
    return isinstance(value, str) and 0 < len(value) <= MAX_URI and "\0" not in value


def _version(value: Any) -> bool:
    return type(value) is int and 0 <= value <= 2**31 - 1


def _reject_constant(value):
    raise ValueError("invalid JSON numeric constant")


def _bounded_int(value):
    if len(value) > 20:
        raise ValueError("JSON integer exceeds limit")
    result = int(value)
    if not -(2**63) <= result < 2**63:
        raise ValueError("JSON integer exceeds limit")
    return result


class Server:
    def __init__(self, output: BinaryIO):
        self.output = output
        self.docs: dict[str, Document] = {}
        self.mode = "legacy"
        self.initialized = False
        self.shutdown = False
        self.exit_code: int | None = None

    def send(self, value):
        write_message(self.output, value)

    def result(self, request_id, value=None):
        self.send({"jsonrpc": "2.0", "id": request_id, "result": value})

    def error(self, request_id, code, message):
        self.send({"jsonrpc": "2.0", "id": request_id,
                   "error": {"code": code, "message": message}})

    def publish(self, uri, diagnostics, version=None):
        params = {"uri": uri, "diagnostics": diagnostics}
        if version is not None:
            params["version"] = version
        self.send({"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics",
                   "params": params})

    def update(self, uri, text, mode, version):
        # Retain only metadata and symbols, even for oversized documents, so
        # a later full synchronization can recover without close/reopen.
        if uri not in self.docs and len(self.docs) >= MAX_DOCS:
            self.publish(uri, [_diagnostic("", "Too many open editor documents.")], version)
            return
        diagnostics, symbols = analyze(text, mode, uri)
        self.docs[uri] = Document(mode, version, symbols)
        self.publish(uri, diagnostics, version)

    def handle(self, message):
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            self.error(None, -32600, "Invalid Request")
            return
        has_id = "id" in message
        request_id = message.get("id")
        method = message.get("method")
        if not isinstance(method, str) or (has_id and not (
                request_id is None or type(request_id) in (int, str))):
            self.error(None, -32600, "Invalid Request")
            return
        params = message.get("params", {})
        if not isinstance(params, dict):
            if has_id:
                self.error(request_id, -32602, "Invalid params")
            return
        if method == "exit" and not has_id:
            self.exit_code = 0 if self.shutdown else 1
            return
        if method == "initialize" and has_id:
            if self.initialized:
                self.error(request_id, -32600, "Server already initialized")
                return
            options = params.get("initializationOptions") or {}
            if not isinstance(options, dict) or options.get("mode", "legacy") not in MODES:
                self.error(request_id, -32602, "mode must be legacy or native")
                return
            self.mode = options.get("mode", "legacy")
            self.initialized = True
            self.result(request_id, {
                "serverInfo": {"name": "Rivet language server"},
                "capabilities": {"positionEncoding": "utf-16",
                    "textDocumentSync": {"openClose": True, "change": 1},
                    "documentSymbolProvider": True},
            })
            return
        if not self.initialized:
            if has_id:
                self.error(request_id, -32002, "Server not initialized")
            return
        if self.shutdown:
            if has_id:
                self.error(request_id, -32600, "Server shut down")
            return
        if method == "shutdown" and has_id:
            self.shutdown = True
            self.result(request_id)
            return
        doc = params.get("textDocument")
        if method == "textDocument/didOpen" and not has_id:
            if not isinstance(doc, dict):
                return
            uri, text, version = doc.get("uri"), doc.get("text"), doc.get("version")
            if not _uri(uri) or not isinstance(text, str) or not _version(version):
                return
            mode = {"rivet-native": "native", "rivet-legacy": "legacy"}.get(
                doc.get("languageId") if isinstance(doc.get("languageId"), str) else "", self.mode)
            if uri in self.docs and version <= self.docs[uri].version:
                return
            self.update(uri, text, mode, version)
            return
        if method == "textDocument/didChange" and not has_id:
            if not isinstance(doc, dict) or not _uri(doc.get("uri")):
                return
            uri, version = doc["uri"], doc.get("version")
            old = self.docs.get(uri)
            changes = params.get("contentChanges")
            if old is None or not _version(version) or version <= old.version:
                return
            if (not isinstance(changes, list) or len(changes) != 1 or
                    not isinstance(changes[0], dict) or "range" in changes[0] or
                    not isinstance(changes[0].get("text"), str)):
                return
            self.update(uri, changes[0]["text"], old.mode, version)
            return
        if method == "textDocument/didClose" and not has_id:
            if isinstance(doc, dict) and _uri(doc.get("uri")):
                uri = doc["uri"]
                self.docs.pop(uri, None)
                self.publish(uri, [])
            return
        if method == "textDocument/documentSymbol" and has_id:
            if not isinstance(doc, dict) or not _uri(doc.get("uri")):
                self.error(request_id, -32602, "Invalid document URI")
                return
            item = self.docs.get(doc["uri"])
            self.result(request_id, item.symbols if item else [])
            return
        if has_id:
            self.error(request_id, -32601, "Method not found")

    def run(self, input_stream: BinaryIO) -> int:
        while self.exit_code is None:
            try:
                body = read_message(input_stream)
            except FrameError:
                # Invalid framing cannot safely be resynchronized.
                return 1
            if body is None:
                return 0 if self.shutdown else 1
            try:
                message = json.loads(body.decode("utf-8"), parse_constant=_reject_constant,
                                     parse_int=_bounded_int)
            except (UnicodeError, ValueError, RecursionError):
                self.error(None, -32700, "Parse error")
                continue
            try:
                self.handle(message)
            except (TypeError, ValueError, OverflowError, RecursionError):
                if isinstance(message, dict) and "id" in message:
                    request_id = message.get("id")
                    self.error(request_id if type(request_id) in (int, str) else None,
                               -32602, "Invalid params")
        return self.exit_code


def main() -> int:
    return Server(sys.stdout.buffer).run(sys.stdin.buffer)


if __name__ == "__main__":
    raise SystemExit(main())
