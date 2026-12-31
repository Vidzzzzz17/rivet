# Locked native projects

Rivet provides an offline project manifest and deterministic source lock.
This is a local-project build tool, not a network package registry or
dependency resolver. It does not download packages, update dependencies, or
run installation scripts.

## Create a project with the CLI

Create a new directory (the parent must already exist) from one of two
offline native templates. The command writes a portable manifest, checked
source, a build-directory ignore rule and a deterministic source lock.
It never overwrites an existing project directory.

```sh
python -m rivet.project --root hello init
python -m rivet.project --root hello status
python -m rivet.project --root hello check
python -m rivet.project --root hello build
./hello/build/hello
```

On Windows, run `.\hello\build\hello.exe`. The default template prints
`Hello, Rivet!`. Choose `--template module` for a two-file example that
prints `42`. Set `--name NAME` if the directory name does not make a
portable project name. A failed filesystem operation during initialization
can leave a partial new directory; inspect it rather than overwriting it.

After editing source, `check` validates native types, contracts' syntax,
and imports without reading or updating the lock. `status --json` reports
source count, manifest version, compiler version, entry and byte-lock
state (`missing`, `current`, or `stale`). It reports output presence only,
not binary provenance or semantic correctness. Use `verify` to check both
the lock and native semantics, and `lock --update` only after reviewing
the changes. None of these commands executes your application.

## Create a project manually

At the project root, create `rivet.json`:

```json
{
  "schema": 1,
  "name": "sample",
  "version": "0.1.0",
  "entry": "src/main.rvt",
  "sources": [
    "src/main.rvt",
    "src/math.rvt"
  ],
  "output": "build/sample"
}
```

Create `src/math.rvt`:

```rivet
fn double(x:i64):i64
    return x*2
end
```

Create `src/main.rvt`:

```rivet
import "math.rvt" as m
say m.double(21)
```

From the project directory, with Rivet installed (or with the Rivet source
directory on PYTHONPATH):

```sh
python -m rivet.project lock
python -m rivet.project verify
python -m rivet.project build
./build/sample
```

On Windows, the output is `build/sample.exe`:

```powershell
python -m rivet.project build
.\build\sample.exe
```

The output is `42`. Python and an installed GCC-compatible C compiler are
required to build, but not to run the resulting executable. System C runtime
libraries may still be required. Pass `--root /path/to/project` before the
subcommand to choose a project explicitly. Pass `--cc clang` after build
to choose an installed compiler.

## Lock and build rules

- The manifest requires exactly the six fields shown. Entry and all
  transitive local imports must be listed in sources.
- Paths must be portable relative paths using forward slashes, without
  parent components, drive prefixes, links, reparse points, Windows device
  names, or case collisions. Output must be a file directly in build/.
  Sources must end in .rvt and be outside build/.
- A project includes at most 64 source files, no more than 1 MiB each or
  8 MiB in total, and 64 KiB of manifest/lock metadata.
- The tool produces canonical JSON in `rivet.lock` with the SHA-256 digest
  of the exact manifest bytes, the compiler package version and a sorted
  list of each source path, size and SHA-256 digest.
- Lock creation checks that the listed sources can be linked and emitted
  as native C. Verify checks both the lock and native semantics; build
  compiles the exact locked snapshot using the normal native compiler.
  Unlisted imports cannot be loaded from the original project: all compiler
  input files are copied from the verified in-memory bytes into a private
  temporary directory first.
- The lock is deterministic across identical source bytes, not a signature
  or guarantee about the authorship of a file. A source edit, changed
  manifest bytes or Rivet version change requires a reviewed lock refresh:

```sh
python -m rivet.project lock --update
python -m rivet.project verify
```

- Output creation never overwrites a pre-existing path. Choose a new
  output name (and refresh the lock) or deliberately remove the old build
  yourself when replacing a binary.

This tool does not promise bit-for-bit reproducible executable binaries:
the installed C toolchain, platform and settings may differ. It does not
sandbox application execution or protect against a hostile process actively
racing directory changes. Build trusted project source and use a trusted
local compiler. No registry dependencies or network access are implemented.
