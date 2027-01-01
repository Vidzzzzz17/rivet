"""Release linker flag selection for supported Windows toolchain targets."""
import subprocess
import unittest
from unittest.mock import patch

from rivet.native import NativeError, _reproducible_link_flags


class LinkFlags(unittest.TestCase):
    def test_ordinary_and_non_windows_builds_do_not_probe(self):
        for system, env in (("nt", {}), ("posix", {"SOURCE_DATE_EPOCH": "1"})):
            with patch("rivet.native.os.name", system), patch.dict("rivet.native.os.environ", env, clear=True), patch("rivet.native.subprocess.run") as run:
                self.assertEqual(_reproducible_link_flags("clang"), [])
                run.assert_not_called()

    def test_distinct_windows_targets(self):
        for target, flags in (
            ("x86_64-pc-windows-msvc\n", ["-Xlinker", "/Brepro", "-Xlinker", "/INCREMENTAL:NO"]),
            ("x86_64-w64-windows-gnu\n", ["-Wl,--no-insert-timestamp"]),
            ("x86_64-w64-mingw32\n", ["-Wl,--no-insert-timestamp"]),
        ):
            with self.subTest(target=target), patch("rivet.native.os.name", "nt"), patch.dict("rivet.native.os.environ", {"SOURCE_DATE_EPOCH": "1"}, clear=True), patch("rivet.native.subprocess.run", return_value=subprocess.CompletedProcess([], 0, target, "")) as run:
                self.assertEqual(_reproducible_link_flags("clang"), flags)
                run.assert_called_once_with(["clang", "-dumpmachine"], capture_output=True, text=True, timeout=10, check=True)

    def test_unknown_target_or_failed_probe_fails_closed(self):
        with patch("rivet.native.os.name", "nt"), patch.dict("rivet.native.os.environ", {"SOURCE_DATE_EPOCH": "1"}, clear=True):
            with patch("rivet.native.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "unknown\n", "")):
                with self.assertRaisesRegex(NativeError, "Unsupported Windows linker target"):
                    _reproducible_link_flags("clang")
            with patch("rivet.native.subprocess.run", side_effect=subprocess.TimeoutExpired("clang", 10)):
                with self.assertRaisesRegex(NativeError, "Cannot determine Windows linker target"):
                    _reproducible_link_flags("clang")
