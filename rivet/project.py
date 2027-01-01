"""Manifest-driven, offline native Rivet project builds.

The manifest explicitly enumerates every allowed source. A lock pins exact
source bytes and compiler version. The native compiler only reads a private
snapshot, rather than resolving imports again in the original project.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from typing import Dict, Sequence

from . import __version__
from .errors import RivetError
from .native import build_native, emit_c

MANIFEST = "rivet.json"
LOCK = "rivet.lock"
MAX_METADATA = 64 * 1024
MAX_FILES = 64
MAX_SOURCE = 1024 * 1024
MAX_TOTAL = 8 * 1024 * 1024
MAX_C_INPUTS = 16
MAX_C_HEADERS = 16
MAX_C_INPUT = 16 * 1024 * 1024
MAX_C_TOTAL = 32 * 1024 * 1024
_COMPONENT = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_VERSION = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-[A-Za-z0-9.-]+)?$")
_RESERVED_WINDOWS = {"CON", "PRN", "AUX", "NUL"} | {
    f"{prefix}{n}" for prefix in ("COM", "LPT") for n in range(1, 10)
}


class ProjectError(RivetError):
    kind = "ProjectError"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _path(value: object) -> str:
    """Accept a small portable subset of project-relative pathnames."""
    if not isinstance(value, str) or not value or len(value) > 512:
        raise ProjectError("Expected a portable project-relative path")
    parts = value.split("/")
    if any(
        not _COMPONENT.fullmatch(part)
        or part in {".", ".."}
        or part.endswith(".")
        or part.split(".")[0].upper() in _RESERVED_WINDOWS
        for part in parts
    ):
        raise ProjectError(f"Invalid project-relative path: {value!r}")
    return value


def _is_link(path: Path) -> bool:
    if path.is_symlink():
        return True
    # Junctions and other Windows reparse points must not redirect a build.
    try:
        attrs = getattr(path.lstat(), "st_file_attributes", 0)
    except FileNotFoundError:
        return False
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _inside(root: Path, relative: str) -> Path:
    path = root
    for part in _path(relative).split("/"):
        path = path / part
        if _is_link(path):
            raise ProjectError(f"Links and reparse points are not allowed: {relative!r}")
    try:
        path.resolve().relative_to(root)
    except (ValueError, OSError, RuntimeError) as exc:
        raise ProjectError(f"Path escapes project: {relative!r}") from exc
    return path


def _read(root: Path, relative: str, limit: int) -> bytes:
    path = _inside(root, relative)
    if not path.is_file():
        raise ProjectError(f"Expected a regular file: {relative!r}")
    # O_NOFOLLOW protects the final component where the platform provides it.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ProjectError(f"Expected a regular file: {relative!r}")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ProjectError(f"File exceeds project size limit: {relative!r}")
    return data


def _decode(data: bytes) -> dict:
    def pairs(items):
        obj = {}
        for key, value in items:
            if key in obj:
                raise ProjectError(f"Duplicate manifest key: {key!r}")
            obj[key] = value
        return obj

    try:
        parsed = json.loads(data.decode("utf-8"), object_pairs_hook=pairs)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ProjectError("Manifest must be valid UTF-8 JSON") from exc
    if not isinstance(parsed, dict):
        raise ProjectError("Manifest must be a JSON object")
    return parsed


def _root(path: Path) -> Path:
    result = Path(path).resolve(strict=True)
    if not result.is_dir():
        raise ProjectError("Project root must be an existing directory")
    return result


def _manifest(root: Path):
    raw = _read(root, MANIFEST, MAX_METADATA)
    doc = _decode(raw)
    required = {"schema", "name", "version", "entry", "sources", "output"}
    if set(doc) not in (required, required | {"foreign"}):
        raise ProjectError("Manifest requires schema, name, version, entry, sources, output and optional foreign")
    if type(doc["schema"]) is not int or doc["schema"] != 1:
        raise ProjectError("Unsupported manifest schema")
    name, version = doc["name"], doc["version"]
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ProjectError("Invalid project name")
    if not isinstance(version, str) or len(version) > 64 or not _VERSION.fullmatch(version):
        raise ProjectError("Version must use major.minor.patch with optional prerelease")
    entry = _path(doc["entry"])
    source_list = doc["sources"]
    if not isinstance(source_list, list) or not 1 <= len(source_list) <= MAX_FILES:
        raise ProjectError("Manifest requires 1..64 explicit source files")
    sources = [_path(item) for item in source_list]
    if any(not item.endswith(".rvt") for item in sources):
        raise ProjectError("Source files must have .rvt extension")
    foreign = doc.get("foreign")
    links, headers = [], []
    if "foreign" in doc:
        if not isinstance(foreign, dict) or set(foreign) != {"link", "headers"}:
            raise ProjectError("Foreign manifest section requires exactly link and headers lists")
        if not isinstance(foreign["link"], list) or not 1 <= len(foreign["link"]) <= MAX_C_INPUTS:
            raise ProjectError("Foreign link requires 1..16 explicitly listed local inputs")
        if not isinstance(foreign["headers"], list) or len(foreign["headers"]) > MAX_C_HEADERS:
            raise ProjectError("Foreign headers requires 0..16 explicitly listed local headers")
        links = [_path(item) for item in foreign["link"]]
        headers = [_path(item) for item in foreign["headers"]]
        if any(Path(item).suffix.lower() not in (".c", ".o", ".obj") for item in links):
            raise ProjectError("Foreign link inputs must be .c, .o or .obj")
        if any(Path(item).suffix.lower() != ".h" for item in headers):
            raise ProjectError("Foreign headers must be .h files")
    all_paths = sources + links + headers
    if len({item.lower() for item in all_paths}) != len(all_paths):
        raise ProjectError("Duplicate or case-colliding project input paths")
    # Avoid file/directory and case collisions on case-insensitive filesystems.
    prefixes = {}
    file_paths = {item.lower() for item in all_paths}
    for item in all_paths:
        parts = item.split("/")
        if parts[0].lower() == "build":
            raise ProjectError("Project inputs may not be stored in the build directory")
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            previous = prefixes.setdefault(prefix.lower(), prefix)
            if previous != prefix:
                raise ProjectError("Case-colliding project input directories")
            if i < len(parts) and prefix.lower() in file_paths:
                raise ProjectError("Project file and directory paths collide")
    if entry not in sources:
        raise ProjectError("Entry must be an explicitly listed source")
    output = _path(doc["output"])
    if len(output.split("/")) != 2 or not output.startswith("build/"):
        raise ProjectError("Output must be one file directly inside build/")
    # Avoid writing source files or metadata through an output alias.
    if output.lower().endswith((".rvt", ".json", ".lock", ".c", ".h", ".o", ".obj")):
        raise ProjectError("Output may not use a source or metadata extension")
    return raw, doc, sorted(sources), links, sorted(headers)


def _collect(root: Path):
    raw, doc, names, links, headers = _manifest(root)
    files: Dict[str, bytes] = {}
    total = 0
    for name in names:
        data = _read(root, name, MAX_SOURCE)
        total += len(data)
        if total > MAX_TOTAL:
            raise ProjectError("Project sources exceed 8 MiB")
        try:
            data.decode("utf-8")
        except UnicodeError as exc:
            raise ProjectError(f"Source is not valid UTF-8: {name!r}") from exc
        files[name] = data
    c_total = 0
    for name in links + headers:
        data = _read(root, name, MAX_SOURCE if name in headers else MAX_C_INPUT)
        if not data:
            raise ProjectError(f"Foreign input is empty: {name!r}")
        c_total += len(data)
        if c_total > MAX_C_TOTAL:
            raise ProjectError("Foreign inputs exceed 32 MiB")
        files[name] = data
    lock = {
        "schema": 1,
        "rivet": __version__,
        "manifest_sha256": _sha(raw),
        "sources": [
            {"path": name, "sha256": _sha(files[name]), "size": len(files[name])}
            for name in names
        ],
    }
    if links:
        def records(paths):
            return [{"path": name, "sha256": _sha(files[name]), "size": len(files[name])}
                    for name in paths]
        lock["foreign"] = {"link": records(links), "headers": records(headers)}
    encoded = (json.dumps(lock, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("utf-8")
    if len(encoded) > MAX_METADATA:
        raise ProjectError("Project lock exceeds metadata size limit")
    return doc, files, encoded


@contextmanager
def _snapshot(files: Dict[str, bytes]):
    with tempfile.TemporaryDirectory(prefix="rivet-project-") as tmp:
        root = Path(tmp)
        for name, data in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        yield root


def _check_source(doc, files, snapshot):
    code = emit_c(files[doc["entry"]].decode("utf-8"),
                  filename=str(snapshot / doc["entry"]), module_root=snapshot)
    needs_c = "#define RIVET_FOREIGN 1\n" in code
    if needs_c != ("foreign" in doc):
        raise ProjectError("Foreign declarations and manifest foreign.link must be specified together")


def _check_lock(root: Path, expected: bytes) -> None:
    if not (root / LOCK).exists() and not _is_link(root / LOCK):
        raise ProjectError("No rivet.lock; run the lock command first")
    if _read(root, LOCK, MAX_METADATA) != expected:
        raise ProjectError("Project lock is stale or invalid; review sources and run lock --update")


# The starter templates use only the native language, not the legacy VM.
_TEMPLATES = {
    "hello": {
        "src/main.rvt": b'say "Hello, Rivet!"\n',
    },
    "module": {
        "src/main.rvt": b'import "math.rvt" as math\nsay math.double(21)\n',
        "src/math.rvt": b'fn double(value: i64): i64\n    return value * 2\nend\n',
    },
}


def init_project(path: Path, name: str = None, template: str = "hello") -> Path:
    """Create and lock a new project without modifying existing directories."""
    target = Path(path).absolute()
    if name is None:
        name = target.name
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ProjectError("Invalid project name; use --name with a portable name")
    _path("build/" + name)  # Excludes reserved Windows device names.
    if template not in _TEMPLATES:
        raise ProjectError("Unknown starter template")
    # Require a new directory beneath an existing parent. Do not follow a
    # symlink at the target, and do not support initializing arbitrary folders.
    if target.exists() or _is_link(target):
        raise ProjectError("Project directory already exists; choose a new --root")
    parent = target.parent.resolve(strict=True)
    if not parent.is_dir():
        raise ProjectError("Project parent must be an existing directory")
    root = parent / target.name
    files = _TEMPLATES[template]
    doc = {
        "schema": 1, "name": name, "version": "0.1.0",
        "entry": "src/main.rvt", "sources": sorted(files),
        "output": "build/" + name,
    }
    # Verify the in-memory starter before creating anything. This needs no
    # installed C toolchain and does not execute the generated application.
    with _snapshot(files) as snapshot:
        _check_source(doc, files, snapshot)
    root.mkdir(exist_ok=False)
    (root / "src").mkdir(exist_ok=False)
    for filename, content in files.items():
        with (root / filename).open("xb") as stream:
            stream.write(content)
    with (root / MANIFEST).open("xb") as stream:
        stream.write((json.dumps(doc, indent=2) + "\n").encode("utf-8"))
    with (root / ".gitignore").open("xb") as stream:
        stream.write(b"/build/\n")
    lock_project(root)
    return root


def check_project(path: Path) -> None:
    """Check native source and imports without reading or altering a lock."""
    root = _root(path)
    doc, files, _ = _collect(root)
    with _snapshot(files) as snapshot:
        _check_source(doc, files, snapshot)


def project_status(path: Path) -> dict:
    """Report byte-lock state, not executable provenance or semantic validity."""
    root = _root(path)
    doc, files, encoded = _collect(root)
    lock = _inside(root, LOCK)
    state = "missing" if not lock.exists() else (
        "current" if _read(root, LOCK, MAX_METADATA) == encoded else "stale"
    )
    output_name = doc["output"]
    if os.name == "nt" and not output_name.lower().endswith(".exe"):
        output_name += ".exe"
    output = _inside(root, output_name)
    return {
        "name": doc["name"], "version": doc["version"],
        "compiler_version": __version__, "entry": doc["entry"],
        "source_count": len(doc["sources"]), "lock": state,
        **({"foreign_link_count": len(doc["foreign"]["link"]),
            "foreign_header_count": len(doc["foreign"]["headers"])} if "foreign" in doc else {}),
        "output": output_name, "output_exists": output.exists(),
    }


def lock_project(path: Path, update: bool = False) -> Path:
    root = _root(path)
    doc, files, encoded = _collect(root)
    # A lock must be usable: imports can only resolve to listed files.
    with _snapshot(files) as snapshot:
        _check_source(doc, files, snapshot)
    dest = _inside(root, LOCK)
    existing = dest.exists()
    if existing:
        if _read(root, LOCK, MAX_METADATA) == encoded:
            return dest
        if not update:
            raise ProjectError("Project lock differs; use lock --update after reviewing changes")
    with tempfile.TemporaryDirectory(prefix=".rivet-lock-", dir=root) as tmp:
        staged = Path(tmp) / LOCK
        staged.write_bytes(encoded)
        if existing:
            # Explicit refresh only; refuse links again before replacement.
            _inside(root, LOCK)
            os.replace(staged, dest)
        else:
            # Exclusive publication does not clobber a newly created lock.
            os.link(staged, dest)
    return dest


def verify_project(path: Path) -> None:
    root = _root(path)
    doc, files, encoded = _collect(root)
    _check_lock(root, encoded)
    with _snapshot(files) as snapshot:
        _check_source(doc, files, snapshot)


def build_project(path: Path, compiler: str = None, *, opt_level="2", intrinsic_checks=False,
                  allow_c=False) -> Path:
    root = _root(path)
    doc, files, encoded = _collect(root)
    _check_lock(root, encoded)
    if "foreign" in doc and allow_c is not True:
        raise ProjectError("Review trusted C inputs and pass --allow-c to build this project")
    output_name = doc["output"]
    if os.name == "nt" and not output_name.lower().endswith(".exe"):
        output_name += ".exe"
    output = _inside(root, output_name)
    if output.exists():
        raise ProjectError(f"Output already exists: {output}")
    # No files are read from project during compilation. A changed source
    # after the snapshot cannot change the executable selected by this lock.
    with _snapshot(files) as snapshot:
        _check_source(doc, files, snapshot)
        links = [snapshot / name for name in doc.get("foreign", {}).get("link", [])]
        output.parent.mkdir(exist_ok=True)
        output = _inside(root, output_name)
        return build_native(files[doc["entry"]].decode("utf-8"), output,
                            filename=str(snapshot / doc["entry"]),
                            compiler=compiler, module_root=snapshot, opt_level=opt_level,
                            intrinsic_checks=intrinsic_checks, link_c=links,
                            compile_cwd=snapshot if links else None)


def main(argv: Sequence[str] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="explicit project directory")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="create a new locked native starter")
    init.add_argument("--name", help="portable project name (default: directory name)")
    init.add_argument("--template", choices=sorted(_TEMPLATES), default="hello")
    commands.add_parser("check", help="check native sources without changing the lock")
    status = commands.add_parser("status", help="report source lock state without building")
    status.add_argument("--json", action="store_true", help="machine-readable status")
    lock = commands.add_parser("lock", help="check sources and create deterministic lock")
    lock.add_argument("--update", action="store_true", help="explicitly replace stale lock")
    commands.add_parser("verify", help="verify lock and native source")
    build = commands.add_parser("build", help="compile locked sources with installed C compiler")
    build.add_argument("--cc", help="local GCC-compatible compiler (default: clang/gcc/cc)")
    build.add_argument("--opt-level", choices=("0","1","2","3","s"),default="2")
    build.add_argument("--intrinsic-checks",action="store_true")
    build.add_argument("--allow-c",action="store_true",
                       help="explicitly trust and link the local C files pinned by this project")
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            print(f"Created {init_project(args.root, args.name, args.template)}")
        elif args.command == "check":
            check_project(args.root)
            print("Native project source checked")
        elif args.command == "status":
            info = project_status(args.root)
            if args.json:
                print(json.dumps(info, sort_keys=True))
            else:
                print(f"{info['name']} {info['version']} | Rivet {info['compiler_version']}")
                print(f"Entry: {info['entry']} ({info['source_count']} sources)")
                print(f"Lock: {info['lock']}")
                if "foreign_link_count" in info:
                    print(f"Trusted C: {info['foreign_link_count']} link inputs, {info['foreign_header_count']} headers")
                present = "present (not verified)" if info["output_exists"] else "missing"
                print(f"Output: {info['output']} ({present})")
        elif args.command == "lock":
            print(f"Locked {lock_project(args.root, args.update)}")
        elif args.command == "verify":
            verify_project(args.root)
            print("Project lock verified")
        else:
            print(f"Built {build_project(args.root, args.cc,opt_level=args.opt_level,intrinsic_checks=args.intrinsic_checks,allow_c=args.allow_c)}")
    except (RivetError, OSError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
