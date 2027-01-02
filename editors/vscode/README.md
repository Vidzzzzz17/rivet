# Rivet Language for VS Code (0.1.10 preview)

A local desktop VS Code extension for .rvt files. It contributes Rivet syntax
highlighting, comments/brackets/indentation, real diagnostic markers and top-level
symbols in Outline and Go to Symbol in Editor. No cloud service, telemetry,
Marketplace account or runtime npm packages are required. This is an experimental
editor preview, not a debugger, completion engine or verified whole-project IDE.

## Install

1. In your trusted environment, install Python 3.9+ and the Rivet compiler
   from the GitHub prerelease or an explicitly chosen source checkout. Using a
   virtual environment is recommended.
2. In VS Code 1.85 or later, open **Extensions** > **…** >
   **Install from VSIX...**, select the supplied rivet-language-0.1.10.vsix,
   or run:

   ~~~sh
   code --install-extension rivet-language-0.1.10.vsix
   ~~~

3. Open a .rvt document in a workspace you trust. Native analysis starts by
   default. The status bar displays the mode or a local startup problem.

The VSIX is an unsigned manual preview, not a Marketplace release. Download it
from the project source you trust and verify SHA256SUMS. Do not disable editor
or OS security protections. See [Rivet releases](https://github.com/Vidzzzzz17/rivet/releases)
for compiler downloads.

## Settings

Open VS Code Settings and search for **Rivet**.

| Setting | Default | Purpose |
| --- | --- | --- |
| rivet.enabled | true | Local diagnostics and symbols |
| rivet.mode | native | Native single-file checking, or legacy syntax only |
| rivet.pythonPath | python | Trusted local Python executable; use the absolute venv interpreter path if needed |
| rivet.sourceDirectory | empty | Optional absolute trusted checkout containing rivet/lsp.py |

Use a Python 3.9+ environment containing rivet-lang or provide a trusted
source checkout. Python is launched in isolated mode (-I), so per-user
site-packages and ambient Python paths are not consulted. A venv installed
wheel works without a source directory; the explicit checkout setting works
without installing the wheel. Relative executable paths such as ./python
or command lines with shell arguments are not interpreted. The Python/source
options are machine scoped to prevent repository-level overrides.

The language server intentionally does not run programs, start a C compiler,
resolve module imports, or access the network. Native files with imports receive
an informational notice: run python -m rivet native-check with the real project
root separately. Legacy mode parses syntax only. Open buffers are bounded to
64 KiB / 8,192 lexer tokens, 16 active documents and 128 symbols; oversized buffers
display an explanatory informational marker and valid subsequent edits recover.
Analysis changes are debounced, outdated diagnostics dropped, and inactive
buffers evicted when the 16-document limit is hit.

Commands in the Command Palette:

- **Rivet: Restart Language Server** resets the local session and reopens buffers.
- **Rivet: Show Language Server Output** shows startup and protocol failures.

If Python is unavailable or cannot import the compiler, the extension keeps
syntax mode intact, shows one useful warning, and waits for a settings change
or explicit restart. It does not silently install anything. The language server
does not run in restricted/untrusted workspaces.

## Build the VSIX

From the repository root:

~~~sh
npm ci --prefix editors/grammar-tests --ignore-scripts --no-audit --no-fund
npm test --prefix editors/grammar-tests
node --test editors/vscode/test/*.test.js
python editors/vscode/package.py
~~~

The package script runs the pinned official @vscode/vsce packaging CLI in a
temporary staging directory; npm may download the packaging tool on the first
run. It includes the original project LICENSE and NOTICE and a copy of the
editor grammar, checking that the copy exactly matches the source grammar.
No external runtime dependency is included. The output defaults to
editors/vscode/dist/rivet-language-0.1.10.vsix; use --output for another
path. It refuses to overwrite an existing output.

Tests exercise the actual Python stdio server (native and legacy diagnostics,
document symbols, edits, bounds and shutdown) and a mock VS Code API adapter.
The separate grammar tests exercise the real TextMate/Oniguruma tokenizer; its
pinned MIT-licensed packages are test-only. These tests are not an actual
desktop VS Code extension-host/UI run.
