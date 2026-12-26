"""The .claude/ and .github/ copies in this repo must match their originals in pipeline/."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


# Inside a pipeline run the copies are written at delivery, after the checks.
@unittest.skipIf(os.environ.get("PIPELINE_CONFINED"), "copies are written at delivery")
class CopiesAreCurrentTests(unittest.TestCase):
    def test_runtime_copies_match_their_originals(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "sync_runtimes.py"), "--check"],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(
            result.returncode, 0,
            f"Stale copies. Run: python3 tools/sync_runtimes.py\n{result.stdout}{result.stderr}",
        )


if __name__ == "__main__":
    unittest.main()
