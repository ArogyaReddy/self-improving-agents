"""Unit tests for tools/checksum.py (compatible with both pytest and unittest)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKSUM_SCRIPT = ROOT / "tools" / "checksum.py"


def run_checksum(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKSUM_SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


class ChecksumTests(unittest.TestCase):
    def test_write_and_verify_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            check_dir = Path(tmp) / "check"
            (check_dir / "cases").mkdir(parents=True)
            case_file = check_dir / "cases" / "task_01.txt"
            case_file.write_text("expected output\n", encoding="utf-8")
            # Ignored metadata files should not break verification
            (check_dir / ".DS_Store").write_text("noise", encoding="utf-8")

            write_res = run_checksum("--write", str(check_dir))
            self.assertEqual(write_res.returncode, 0, write_res.stderr)
            self.assertTrue((check_dir / "CHECKSUMS").is_file())

            verify_res = run_checksum("--verify", str(check_dir))
            self.assertEqual(verify_res.returncode, 0, verify_res.stderr)
            self.assertIn("OK: Verified 1 locked files", verify_res.stdout)

    def test_verify_detects_modified_missing_and_untracked_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            check_dir = Path(tmp) / "check"
            check_dir.mkdir()
            a = check_dir / "a.txt"
            b = check_dir / "b.txt"
            a.write_text("alpha", encoding="utf-8")
            b.write_text("beta", encoding="utf-8")
            self.assertEqual(run_checksum("--write", str(check_dir)).returncode, 0)

            # Modify a, delete b, add untracked c
            a.write_text("tampered", encoding="utf-8")
            b.unlink()
            (check_dir / "c.txt").write_text("sneaky", encoding="utf-8")

            res = run_checksum("--verify", str(check_dir))
            self.assertEqual(res.returncode, 1)
            self.assertIn("MODIFIED: a.txt", res.stderr)
            self.assertIn("MISSING:  b.txt", res.stderr)
            self.assertIn("UNTRACKED:c.txt", res.stderr)

    def test_verify_fails_when_manifest_missing_or_malformed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            check_dir = Path(tmp) / "check"
            check_dir.mkdir()

            missing_res = run_checksum("--verify", str(check_dir))
            self.assertEqual(missing_res.returncode, 1)
            self.assertIn("Missing checksum manifest", missing_res.stderr)

            (check_dir / "CHECKSUMS").write_text("not-a-valid-line\n", encoding="utf-8")
            malformed_res = run_checksum("--verify", str(check_dir))
            self.assertEqual(malformed_res.returncode, 1)
            self.assertIn("Malformed line 1", malformed_res.stderr)


if __name__ == "__main__":
    unittest.main()
