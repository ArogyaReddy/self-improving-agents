"""ISS-0017: the entry scripts work when started with the old system python3."""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

from tests.support import needs_host

ROOT = Path(__file__).resolve().parents[1]
OLD_PYTHON = Path("/usr/bin/python3")


@unittest.skipUnless(OLD_PYTHON.is_file(), "no system python3")
@needs_host
class OldPythonTests(unittest.TestCase):
    def test_entry_scripts_switch_to_the_supported_interpreter(self) -> None:
        for name in ("pipeline", "replay", "improve"):
            direct = subprocess.run(
                [str(OLD_PYTHON), f"tools/{name}.py", "--python-version"],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertEqual(direct.stdout.strip(), "3.12", f"{name}: {direct.stderr}")


if __name__ == "__main__":
    unittest.main()
