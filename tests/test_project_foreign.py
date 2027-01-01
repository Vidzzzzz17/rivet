"""Explicit opt-in project-local C inputs, verified bytes and snapshot builds."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from rivet.errors import RivetError
from rivet.project import (build_project, check_project, lock_project,
                           project_status, verify_project, ProjectError)
from rivet.native import build_native

CC=next((c for c in ("clang","gcc","cc") if shutil.which(c)),None)
SOURCE="""extern fn fill(data:&mut bytes,x:u8):i64 as rivet_ffi_fill
let data=buffer(2)
say fill(&mut data,u8(21))
say i64(data[0])+i64(data[1])
"""
ADAPTER="""#include <stdint.h>
#include "config.h"
int64_t rivet_ffi_fill(uint8_t *p,int64_t n,uint8_t x) {
    for(int64_t i=0;i<n;i++) p[i]=(uint8_t)(x+OFFSET);
    return n;
}
"""


class ForeignProjects(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        (self.root/"src").mkdir()
        (self.root/"c").mkdir()
        self.source=self.root/"src/main.rvt"
        self.adapter=self.root/"c/adapter.c"
        self.header=self.root/"c/config.h"
        self.source.write_text(SOURCE,encoding="utf-8")
        self.adapter.write_text(ADAPTER,encoding="utf-8")
        self.header.write_text("#define OFFSET 0\n",encoding="utf-8")
        self.doc={"schema":1,"name":"adapter","version":"0.1.0",
                  "entry":"src/main.rvt","sources":["src/main.rvt"],"output":"build/adapter",
                  "foreign":{"link":["c/adapter.c"],"headers":["c/config.h"]}}
        self.write()

    def write(self):
        (self.root/"rivet.json").write_text(json.dumps(self.doc),encoding="utf-8")

    def run_cli(self,*args):
        return subprocess.run([sys.executable,"-m","rivet.project","--root",str(self.root),*args],
                              capture_output=True,timeout=30)

    def test_deterministic_lock_includes_exact_foreign_bytes(self):
        with patch("rivet.project.build_native",side_effect=AssertionError("compiler invoked")):
            check_project(self.root)
            lock=lock_project(self.root)
            initial=lock.read_bytes()
            self.assertEqual(lock_project(self.root).read_bytes(),initial)
            verify_project(self.root)
            info=project_status(self.root)
        self.assertEqual((info["source_count"],info["foreign_link_count"],info["foreign_header_count"],info["lock"]),(1,1,1,"current"))
        doc=json.loads(initial)
        for group,path in (("link",self.adapter),("headers",self.header)):
            data=path.read_bytes()
            self.assertEqual(doc["foreign"][group],[{"path":path.relative_to(self.root).as_posix(),
                                                    "size":len(data),"sha256":hashlib.sha256(data).hexdigest()}])
        self.header.write_text("#define OFFSET 1\n",encoding="utf-8")
        self.assertEqual(project_status(self.root)["lock"],"stale")
        with self.assertRaisesRegex(ProjectError,"stale"):
            build_project(self.root,CC,allow_c=True)
        with self.assertRaisesRegex(ProjectError,"stale"):
            verify_project(self.root)
        with self.assertRaisesRegex(ProjectError,"differs"):
            lock_project(self.root)
        self.assertFalse((self.root/"build").exists())
        lock_project(self.root,update=True)
        self.adapter.write_bytes(self.adapter.read_bytes()+b"\n")
        with self.assertRaisesRegex(ProjectError,"stale"):
            verify_project(self.root)

    def test_old_manifest_shape_and_missing_or_extra_foreign_declaration(self):
        self.source.write_text("say 42\n",encoding="utf-8")
        with self.assertRaisesRegex(ProjectError,"specified together"):
            lock_project(self.root)
        self.doc.pop("foreign");self.write()
        lock=lock_project(self.root)
        self.assertNotIn("foreign",json.loads(lock.read_bytes()))
        self.assertNotIn("foreign_link_count",project_status(self.root))
        self.source.write_text(SOURCE,encoding="utf-8")
        with self.assertRaisesRegex(ProjectError,"specified together"):
            lock_project(self.root,update=True)

    def test_link_requires_explicit_opt_in_before_output(self):
        lock_project(self.root)
        with patch("rivet.project.build_native",side_effect=AssertionError("compiler invoked")):
            with self.assertRaisesRegex(ProjectError,"--allow-c"):
                build_project(self.root,CC)
        self.assertFalse((self.root/"build").exists())
        p=self.run_cli("build")
        self.assertNotEqual(p.returncode,0)
        self.assertIn(b"--allow-c",p.stderr)
        self.assertFalse((self.root/"build").exists())

    def test_portable_paths_bounds_no_aliases_or_unlisted_inputs(self):
        original=self.doc["foreign"]
        for foreign in (None,{},{"link":[],"headers":[]},{"link":"c/adapter.c","headers":[]},
                        {"link":["../adapter.c"],"headers":[]},{"link":["C:/adapter.c"],"headers":[]},
                        {"link":["build/x.c"],"headers":[]},{"link":["c/adapter.c","C/ADAPTER.C"],"headers":[]},
                        {"link":["c/adapter.c"],"headers":["C/config.h"]},
                        {"link":["c/adapter.c"],"headers":["c/adapter.c"]},
                        {"link":["c/adapter.c"],"headers":["c/adapter.c/inside.h"]},
                        {"link":["c/config.h"],"headers":[]},
                        {"link":["c/adapter.c"]*17,"headers":[]},
                        {"link":["c/adapter.c"],"headers":["c/config.h"]*17},
                        {"link":["c/adapter.c"],"headers":[],"flags":["-I/"]}):
            self.doc["foreign"]=foreign;self.write()
            with self.subTest(foreign=foreign),self.assertRaises(ProjectError):
                lock_project(self.root)
            self.assertFalse((self.root/"rivet.lock").exists())
        self.doc["foreign"]=original;self.write()
        self.adapter.write_bytes(b"")
        with self.assertRaisesRegex(ProjectError,"empty"):
            lock_project(self.root)
        self.adapter.write_bytes(b" "*(16*1024*1024+1))
        with self.assertRaisesRegex(ProjectError,"size limit"):
            lock_project(self.root)

    def test_redirected_c_inputs_refused(self):
        self.adapter.unlink()
        outside=self.root/"unlisted.c"
        outside.write_text(ADAPTER,encoding="utf-8")
        try:
            self.adapter.symlink_to(outside)
        except (OSError,NotImplementedError):
            self.skipTest("Symlinks unavailable")
        with self.assertRaisesRegex(ProjectError,"Links"):
            lock_project(self.root)
        self.assertFalse((self.root/"rivet.lock").exists())

    @unittest.skipUnless(CC,"C compiler required")
    def test_native_cli_build_link_header_and_no_overwrite(self):
        self.assertEqual(self.run_cli("lock").returncode,0)
        self.assertEqual(self.run_cli("verify").returncode,0)
        p=self.run_cli("build","--allow-c","--cc",CC)
        self.assertEqual(p.returncode,0,p.stderr)
        exe=self.root/"build"/("adapter.exe" if os.name=="nt" else "adapter")
        self.assertEqual(subprocess.check_output([str(exe)],timeout=10).splitlines(),[b"2",b"42"])
        before=exe.read_bytes()
        with self.assertRaisesRegex(ProjectError,"already exists"):
            build_project(self.root,CC,allow_c=True)
        self.assertEqual(exe.read_bytes(),before)

    @unittest.skipUnless(CC,"C compiler required")
    def test_snapshot_uses_verified_c_bytes_after_original_changes(self):
        lock_project(self.root)
        original=self.adapter.read_bytes()
        def mutate_then_build(*args,**kwargs):
            linked=kwargs["link_c"][0]
            self.assertNotEqual(linked,self.adapter)
            self.assertEqual(linked.read_bytes(),original)
            self.assertEqual(kwargs["compile_cwd"],kwargs["module_root"])
            self.adapter.write_text("this is no longer valid C",encoding="utf-8")
            self.header.write_text("#define OFFSET 90\n",encoding="utf-8")
            return build_native(*args,**kwargs)
        with patch("rivet.project.build_native",side_effect=mutate_then_build):
            exe=build_project(self.root,CC,allow_c=True)
        self.assertEqual(subprocess.check_output([str(exe)],timeout=10).splitlines(),[b"2",b"42"])
        self.assertEqual(project_status(self.root)["lock"],"stale")

    @unittest.skipUnless(CC,"C compiler required")
    def test_unlisted_local_header_not_copied_and_no_partial_binary(self):
        # This source includes a sibling header. The original exists,
        # but the manifest deliberately omits it.
        self.doc["foreign"]["headers"]=[];self.write()
        lock_project(self.root)
        with self.assertRaisesRegex(RivetError,"C compiler failed"):
            build_project(self.root,CC,allow_c=True)
        self.assertEqual(list((self.root/"build").iterdir()),[])

    @unittest.skipUnless(CC,"C compiler required")
    def test_binary_object_input_and_header_hash(self):
        obj=self.root/"c"/("adapter.obj" if os.name=="nt" else "adapter.o")
        subprocess.run([CC,"-std=c11","-c",str(self.adapter),"-o",str(obj)],check=True,timeout=30)
        self.doc["foreign"]={"link":[obj.relative_to(self.root).as_posix()],"headers":["c/config.h"]}
        self.write()
        lock_project(self.root)
        exe=build_project(self.root,CC,allow_c=True)
        self.assertEqual(subprocess.check_output([str(exe)],timeout=10).splitlines(),[b"2",b"42"])
        obj.write_bytes(obj.read_bytes()+b"\0")
        self.assertEqual(project_status(self.root)["lock"],"stale")
