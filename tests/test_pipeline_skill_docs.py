"""Unit tests locking in the --target documentation of the /pipeline skill."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL_MD = ROOT / "pipeline" / "skills" / "pipeline" / "SKILL.md"


class PipelineSkillDocsTests(unittest.TestCase):
    def test_documents_target_flag_and_example(self) -> None:
        text = SKILL_MD.read_text(encoding="utf-8")
        self.assertIn("--target", text)
        self.assertIn("practice", text)
        self.assertIn("repo", text)
        self.assertIn("tools/pipeline.py --target repo", text)


if __name__ == "__main__":
    unittest.main()
