"""Build the dependency-free Rivet editor preview with the pinned VS Code packager."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
EXTENSION = ROOT / "editors" / "vscode"
VSCE = "@vscode/vsce@3.6.2"
FILES = ("package.json", "extension.js", "client.js", "language-configuration.json",
         "syntaxes/rivet.tmLanguage.json", "README.md", "CHANGELOG.md")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    package = json.loads((EXTENSION / "package.json").read_text(encoding="utf-8"))
    output = (args.output or EXTENSION / "dist" /
              f'{package["name"]}-{package["version"]}.vsix').resolve()
    if output.exists():
        parser.error(f"Refusing to overwrite {output}")
    if (EXTENSION / "syntaxes/rivet.tmLanguage.json").read_bytes() != (ROOT / "editors/rivet.tmLanguage.json").read_bytes():
        parser.error("Packaged syntax grammar differs from canonical editors/rivet.tmLanguage.json")
    if package.get("dependencies") or package.get("extensionDependencies"):
        parser.error("Expected a dependency-free extension")
    output.parent.mkdir(parents=True, exist_ok=True)
    npm = shutil.which("npm")
    if not npm:
        parser.error("Node.js and npm are required only to package the VSIX")
    with tempfile.TemporaryDirectory(prefix="rivet-vscode-") as directory:
        stage = Path(directory)
        for filename in FILES:
            p = stage / filename
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(EXTENSION / filename, p)
        for filename in ("LICENSE", "NOTICE"):
            shutil.copyfile(ROOT / filename, stage / filename)
        packed = stage / "rivet.vsix"
        subprocess.run([npm, "exec", "--yes", "--package", VSCE, "--",
                        "vsce", "package", "--no-dependencies", "--out", str(packed)],
                       cwd=stage, check=True)
        with zipfile.ZipFile(packed) as z:
            names = set(z.namelist())
            aliases = {"README.md":"readme.md", "CHANGELOG.md":"changelog.md", "LICENSE":"LICENSE.txt"}
            required = {"[Content_Types].xml", "extension.vsixmanifest"} | {
                "extension/" + aliases.get(f,f) for f in (*FILES,"LICENSE","NOTICE")}
            if not required <= names:
                raise ValueError(f"Invalid VSIX: missing {required - names}")
            if any("node_modules/" in name or name.startswith("extension/test/") for name in names):
                raise ValueError("Unexpected runtime dependency or test payload in VSIX")
            for filename in (*FILES, "LICENSE", "NOTICE"):
                if z.read("extension/" + aliases.get(filename,filename)) != (stage / filename).read_bytes():
                    raise ValueError(f"VSIX source fidelity mismatch: {filename}")
        # Exclusive output creation also protects against concurrent builds.
        with output.open("xb") as target, packed.open("rb") as source:
            shutil.copyfileobj(source,target)
    print("Packaged",output)
    print("SHA256",hashlib.sha256(output.read_bytes()).hexdigest())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
