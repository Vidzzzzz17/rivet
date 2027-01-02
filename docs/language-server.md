# Rivet language server (development preview)

Rivet includes a dependency-free Language Server Protocol (LSP) server using
JSON-RPC 2.0 over standard input and output. It is intended for local editors,
not a public network service. It uses the real Rivet lexer/parser and, for a
native source file without imports, the native compiler's type/ownership checks.

## Run

From the Rivet repository root, with Python 3.9 or later:

~~~
python -m rivet.lsp
~~~

The process speaks Content-Length-framed UTF-8 JSON; it does not print a
human-readable prompt. An editor's LSP client launches it with that command,
receives diagnostics when a document opens/changes, requests declaration
symbols, and shuts it down when the session ends.

Choose the source dialect using client initializationOptions:

~~~
{"mode": "native"}
~~~

The default mode is legacy. An open document with languageId "rivet-native"
or "rivet-legacy" overrides the default; languageId "rivet" uses that default.

- **Native:** syntax, type, ownership and checked-emitter diagnostics for
  single-file source. Native files with imports receive syntax checks and an
  informational note to use native-check in the project; imported files are
  never read or linked by the server.
- **Legacy:** syntax diagnostics only. The advisory constant evaluator is
  intentionally not used on arbitrary editor buffer contents.
- Both modes receive top-level function, struct, enum, and variable symbols
  when the document parses successfully. Locations use UTF-16 offsets.

Full document synchronization (change kind 1) and open/close are advertised.
Stale versions and incremental edits are ignored. Documents are bounded to
64 KiB of UTF-8, 8,192 lexer tokens, 16 simultaneous open URIs, 128 symbols
per document and 512 KiB per incoming JSON frame. After an oversized edit,
a later valid full edit recovers normally. The server never opens a URI,
runs the source program, launches the C compiler, or accesses the network.
Generated C is discarded in memory.

## Neovim example

Configure a local LSP client with an absolute repository path (replace the
placeholder and use the Python executable available on your machine).
For Neovim with vim.lsp.start support, put this snippet in your personal
configuration:

~~~lua
vim.filetype.add({ extension = { rvt = "rivet" } })
vim.api.nvim_create_autocmd("FileType", {
  pattern = "rivet",
  callback = function()
    vim.lsp.start({
      name = "rivet",
      cmd = { "python", "-m", "rivet.lsp" },
      cmd_cwd = "/absolute/path/to/rivet",
      root_dir = vim.fn.getcwd(),
      init_options = { mode = "native" },
    })
  end,
})
~~~

Other LSP-capable clients can launch the same command and use the same
initialization option. The existing TextMate grammar remains separate for
syntax highlighting. An installable unsigned [VS Code extension preview](../editors/vscode/README.md) now integrates local native/legacy diagnostics and document symbols through the actual stdio server. Install the [manual VSIX](../editors/vscode/preview/rivet-language-0.1.10.vsix) after checking its [SHA-256](../editors/vscode/preview/SHA256SUMS). Debugger, go-to-definition, completion, rename, project-wide semantics and live desktop extension-host UI testing are not yet included; the protocol and editor adapter are covered by subprocess and mock API tests.

## Test

~~~
python -m unittest discover -s tests -p test_lsp.py
~~~

The tests include a real stdio lifecycle, syntax/native type errors, correction
via full edit, declaration symbols, close, shutdown and exit; as well as
UTF-16 ranges, import isolation and bounded malformed messages.
