"""The office zip must hold a complete, current install and nothing private."""

from __future__ import annotations

import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools.package_office import ZIP_PATH, package


def _contents(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _fresh() -> dict[str, bytes]:
    with tempfile.TemporaryDirectory() as tmp:
        return _contents(package(Path(tmp) / "office.zip"))


class OfficePackageTests(unittest.TestCase):
    def test_holds_the_installer_and_plugin_and_nothing_private(self) -> None:
        names = set(_fresh())

        for wanted in (
            "axon-pipeline-office/install.sh",
            "axon-pipeline-office/START-HERE.md",
            "axon-pipeline-office/plugin/.claude-plugin/marketplace.json",
            "axon-pipeline-office/plugin/plugins/axon-pipeline/lib/tools/pipeline.py",
        ):
            self.assertIn(wanted, names)
        for name in names:
            for banned in ("pipeline-runs", "pipeline-checks", "practice-repo", "-token", ".zip"):
                self.assertNotIn(banned, name)

    def test_the_installer_is_executable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with zipfile.ZipFile(package(Path(tmp) / "office.zip")) as archive:
                mode = archive.getinfo("axon-pipeline-office/install.sh").external_attr >> 16

        self.assertTrue(mode & 0o100)

    # Inside a pipeline run the zip is rebuilt by the Manager after delivery.
    @unittest.skipIf(os.environ.get("PIPELINE_CONFINED"), "rebuilt after delivery")
    def test_the_committed_zip_is_current(self) -> None:
        self.assertTrue(ZIP_PATH.is_file(), "Run: python3 tools/package_office.py")
        committed, fresh = _contents(ZIP_PATH), _fresh()
        changed = sorted(
            n for n in committed.keys() | fresh.keys() if committed.get(n) != fresh.get(n)
        )
        self.assertEqual(changed, [], "Stale zip. Run: python3 tools/package_office.py")


if __name__ == "__main__":
    unittest.main()
