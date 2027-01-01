"""Check provenance and archive reception without publishing a release."""
import base64
import hashlib
import json
from pathlib import Path
import stat
import shutil
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from rivet import __version__
from scripts.collect_preview_release import (REPO, MATRIX, PREFIX, validate_run,
    validate_jobs, validate_artifacts, expected_names, read_archive, pack, collect)
from scripts.accept_preview import sha256


class ProvenanceTests(unittest.TestCase):
    def test_exact_main_run(self):
        commit = "a" * 40
        run = dict(name="Rivet CI", path=".github/workflows/ci.yml", event="push",
                   head_branch="main", head_sha=commit, status="completed",
                   conclusion="success", head_repository={"full_name": REPO})
        validate_run(run, commit)
        for key, value in (("event", "pull_request"), ("head_sha", "b"*40),
                           ("head_branch", "other"), ("conclusion", "failure"),
                           ("head_repository", {"full_name": "other/repo"})):
            with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, "exact main"):
                validate_run(dict(run, **{key: value}), commit)

    def test_complete_jobs_and_artifacts(self):
        jobs = [{"name": f"language ({m[3]})", "status": "completed", "conclusion": "success"}
                for m in MATRIX.values()]
        validate_jobs({"total_count": 4, "jobs": jobs})
        with self.assertRaises(RuntimeError):
            validate_jobs({"total_count": 4, "jobs": jobs[:-1] + [jobs[0]]})
        rows = [{"name": PREFIX+k, "id": i+1, "expired": False, "size_in_bytes": 100,
                 "digest": "sha256:"+"a"*64} for i,k in enumerate(MATRIX)]
        self.assertEqual(validate_artifacts({"total_count": 4, "artifacts": rows}), rows)
        for key, value in (("digest", "bad"), ("expired", True), ("id", 2), ("size_in_bytes", 0)):
            bad = [dict(rows[0], **{key: value}), *rows[1:]]
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                validate_artifacts({"total_count": 4, "artifacts": bad})


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.version = __version__
        self.key = "windows-latest-py3.12"
        self.execs, self.names = expected_names(self.key, self.version)

    def make(self, *, machine=None, extra=None, missing=None, wrong_manifest=False, duplicate=False):
        wheel = self.root / f"rivet_lang-{self.version}-py3-none-any.whl"
        dist = f"rivet_lang-{self.version}.dist-info"
        entries = {
            f"{dist}/METADATA": f"Metadata-Version: 2.4\nName: rivet-lang\nVersion: {self.version}\nLicense-Expression: Apache-2.0\n\n".encode(),
            f"{dist}/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
            f"{dist}/licenses/LICENSE": b"license fixture", f"{dist}/licenses/NOTICE": b"notice fixture",
            "rivet/__init__.py": b"fixture, not executable",
        }
        record = "".join(f"{n},sha256={base64.urlsafe_b64encode(hashlib.sha256(v).digest()).decode().rstrip('=')},{len(v)}\n"
                         for n,v in entries.items()) + f"{dist}/RECORD,,\n"
        with ZipFile(wheel, "w") as z:
            for name,data in entries.items():
                z.writestr(name, data)
            z.writestr(f"{dist}/RECORD", record)
        assets = {n: (wheel.read_bytes() if n == wheel.name else b"fixture") for n in self.names-{"manifest.json", "SHA256SUMS"}}
        system, expected_machine, python, _, _ = MATRIX[self.key]
        manifest = {"rivet": self.version, "system": system, "machine": machine or expected_machine, "python": python+".10",
                    "preview": True, "signed": False,
                    "assets": [{"name": n, "bytes": len(v), "sha256": hashlib.sha256(v).hexdigest()} for n,v in sorted(assets.items())]}
        assets["manifest.json"] = json.dumps(manifest).encode()
        assets["SHA256SUMS"] = "".join(f"{a['sha256']}  {a['name']}\n" for a in manifest["assets"]).encode()
        if wrong_manifest:
            assets[next(iter(self.execs))] = b"modified"
        if missing:
            del assets[missing]
        if extra:
            assets[extra] = b"unexpected"
        path = self.root / "input.zip"
        with ZipFile(path,"w") as z:
            for n,v in assets.items():
                z.writestr(n,v)
            if duplicate:
                z.writestr("manifest.json",assets["manifest.json"])
        return path

    def read(self, path):
        return read_archive(path, self.root/"extracted", self.key, self.version, "sha256:"+sha256(path))

    def test_real_validator_cross_platform_and_repack(self):
        manifest, wheel, execs = self.read(self.make())
        self.assertEqual(len(manifest["assets"]), 37)
        self.assertEqual(execs,self.execs)
        target = self.root/"repacked.zip"
        pack(target, self.root/"extracted", execs)
        with ZipFile(target) as z:
            self.assertEqual(set(z.namelist()),self.names)
            self.assertTrue(all((z.getinfo(n).external_attr >> 16) & stat.S_IXUSR for n in execs))

    def test_wrong_outer_hash(self):
        path = self.make()
        with self.assertRaisesRegex(RuntimeError, "digest"):
            read_archive(path,self.root/"extracted",self.key,self.version,"sha256:"+"0"*64)
        self.assertFalse((self.root/"extracted").exists())

    def test_wrong_machine(self):
        with self.assertRaisesRegex(RuntimeError,"platform mismatch"):
            self.read(self.make(machine="arm64"))

    def test_missing_asset(self):
        with self.assertRaisesRegex(RuntimeError,"archive entries"):
            self.read(self.make(missing=next(iter(self.execs))))

    def test_path_escape(self):
        with self.assertRaisesRegex(RuntimeError,"archive entries"):
            self.read(self.make(extra="../unsafe"))
        self.assertFalse((self.root/"unsafe").exists())

    def test_modified_asset_with_fresh_outer_hash(self):
        with self.assertRaisesRegex(RuntimeError,"Wrong asset size|Checksum mismatch"):
            self.read(self.make(wrong_manifest=True))

    def test_duplicate(self):
        with self.assertWarns(UserWarning):
            path=self.make(duplicate=True)
        with self.assertRaisesRegex(RuntimeError,"duplicate"):
            self.read(path)


    def test_complete_read_only_collection(self):
        commit = "a"*40
        archive_paths = {}
        rows = []
        for i, key in enumerate(MATRIX, 1):
            self.key = key
            self.execs, self.names = expected_names(key, self.version)
            path = self.make().rename(self.root/(key+".zip"))
            archive_paths[i] = path
            rows.append({"name": PREFIX+key, "id": i, "expired": False,
                         "size_in_bytes": path.stat().st_size, "digest": "sha256:"+sha256(path)})
        jobs = [{"name": f"language ({m[3]})", "status": "completed", "conclusion": "success"} for m in MATRIX.values()]
        base = {"event": "push", "head_branch": "main", "head_sha": commit, "status": "completed",
                "conclusion": "success", "head_repository": {"full_name": REPO}}
        def api(path):
            if path.endswith("git/ref/heads/main"):
                return {"object": {"sha": commit}}
            if path.endswith("runs/11"):
                return dict(base, name="Rivet CI", path=".github/workflows/ci.yml")
            if path.endswith("runs/12"):
                return dict(base, name="CodeQL", path=".github/workflows/codeql.yml")
            if path.endswith("11/jobs?per_page=100"):
                return {"total_count": 4, "jobs": jobs}
            if path.endswith("12/jobs?per_page=100"):
                return {"total_count": 1, "jobs": [{"name": "Analyze Python compiler", "status": "completed", "conclusion": "success"}]}
            if path.endswith("11/artifacts?per_page=100"):
                return {"total_count": 4, "artifacts": rows}
            self.fail("Unexpected API: "+path)
        output = self.root/"collected"
        with patch("scripts.collect_preview_release.api", side_effect=api), patch("scripts.collect_preview_release.download", side_effect=lambda row,path: shutil.copyfile(archive_paths[row["id"]],path)), patch("scripts.collect_preview_release.subprocess.check_output",side_effect=[commit+"\n",""]) as git:
            collect(commit,"11","12",output)
            self.assertEqual(git.call_count,2)
        manifest = json.loads((output/"RELEASE-MANIFEST.json").read_text())
        self.assertEqual(len(list(output.iterdir())),7)
        self.assertEqual(manifest["codeql_run"],"12")
        self.assertEqual(manifest["commit"],commit)
        self.assertEqual(len(manifest["assets"]),5)
        self.assertEqual(len(manifest["platforms"]),4)
        self.assertFalse(manifest["signed"])
        for row in manifest["assets"]:
            self.assertEqual(sha256(output/row["name"]),row["sha256"])
