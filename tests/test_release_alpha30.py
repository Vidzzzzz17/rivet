"""Release metadata regression: Windows and POSIX wheel headers."""
import unittest
from scripts.release_alpha30 import validate_metadata

BASE = b"Metadata-Version: 2.4\nName: rivet-lang\nVersion: 1.2.0a30\nLicense-Expression: Apache-2.0\n\n"

class ReleaseMetadataTests(unittest.TestCase):
    def test_posix_and_windows_metadata(self):
        validate_metadata(BASE)
        validate_metadata(BASE.replace(b"\n", b"\r\n"))

    def test_reject_incorrect_or_ambiguous_metadata(self):
        for data in (
            BASE.replace(b"rivet-lang", b"other"),
            BASE.replace(b"1.2.0a30", b"1.2.0a31"),
            BASE.replace(b"Apache-2.0", b"MIT"),
            BASE.replace(b"Name: rivet-lang", b"Name: rivet-lang\nName: other"),
            BASE.replace(b"Version: 1.2.0a30", b"Version: 1.2.0a30\nVersion: 1.2.0a29"),
            b"Metadata-Version: 2.4\n\nName: rivet-lang\nVersion: 1.2.0a30\n",
        ):
            with self.subTest(data=data), self.assertRaises(RuntimeError):
                validate_metadata(data)

if __name__ == "__main__":
    unittest.main()
