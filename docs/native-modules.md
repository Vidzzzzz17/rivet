# Native multi-file modules (alpha 6)

Write separate native source files and link them at build time. This is
static source linking, not runtime loading or package installation.

`lib/ops.rvt`:

```rivet
struct Header
    field size: i64
end
fn make(size: i64): Header
    return Header(size)
end
```

`main.rvt`:

```rivet
import "lib/ops.rvt" as ops
let header: ops.Header = ops.make(12)
say header.size
```

`from "lib/ops.rvt" import make, Header as H` also works. A module exports
its own top-level record and function declarations; imports are not
automatically re-exported. Namespaces are distinct even if two source files
define the same names. A diamond dependency is linked once.

## Build and link rules

- Imports must precede all declarations and executable statements. Records
  precede functions; functions precede executable statements. An imported
  file may declare records and functions but cannot run top-level statements.
- Module paths are relative .rvt paths using forward slashes, resolved relative
  to the importing file. The default root is the entry file's directory.
  Pass `--project-root PATH` to a native build/check/emit command to select a
  broader project explicitly. Existing canonical paths must stay inside this
  root; absolute paths, external symlinks and path escapes are rejected.
- The linker rejects cycles, missing exports, conflicting aliases, and local
  bindings that shadow visible module symbols. Imported functions keep their
  declarations before entry code. Concrete functions support forward and recursive calls; generic specialization remains declaration-ordered.
- Source limit: 64 files including entry, 1 MiB per file, 8 MiB total.
  Source text is UTF-8; error diagnostics identify the source file and line.
- The Python library API requires an explicit `module_root` argument for
  module reads. With no root it fails rather than inspecting ambient files.
  Module loading performs no network request, package install or execution.
- This is not a malicious-source sandbox or verified incremental compiler.
  Use trusted local source, as with any compiler.

```sh
python -m rivet native-check examples/systems/project/main.rvt
python -m rivet build examples/systems/project/main.rvt -o project
./project
```

The example combines a record type, namespace and explicit imports, shared
borrowing and ownership transfer across source files. Its output is 7, 45, 45.
