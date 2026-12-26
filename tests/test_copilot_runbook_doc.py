"""Unit tests locking in the person-required Copilot/VS Code runbook in section 8."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN_MD = ROOT / "docs" / "04-pipeline-plan.md"


def _section_8(text: str) -> str:
    start = text.index("## 8. Setup & manual steps status")
    end = text.index("## 9. Decisions")
    return text[start:end]


class CopilotRunbookDocTests(unittest.TestCase):
    def test_lists_ordered_steps_for_login_token_and_live_run(self) -> None:
        section = _section_8(PLAN_MD.read_text(encoding="utf-8"))
        self.assertIn("copilot", section)
        self.assertIn("/login", section)
        self.assertIn("COPILOT_GITHUB_TOKEN", section)
        self.assertIn("--runtime copilot", section)

    def test_lists_plugin_kit_try_in_separate_project(self) -> None:
        section = _section_8(PLAN_MD.read_text(encoding="utf-8"))
        self.assertIn("tools/build_plugin.py", section)
        self.assertIn("separate", section.lower())

    def test_lists_vs_code_and_vs_code_insiders_as_distinct_steps(self) -> None:
        section = _section_8(PLAN_MD.read_text(encoding="utf-8"))
        self.assertIn("**VS Code**", section)
        self.assertIn("**VS Code Insiders**", section)
        vs_code_index = section.index("**VS Code**")
        insiders_index = section.index("**VS Code Insiders**")
        self.assertLess(vs_code_index, insiders_index)
        # The Insiders step must be its own explicit instruction, not a
        # one-line "same as VS Code" dismissal.
        insiders_step = section[insiders_index : insiders_index + 400]
        self.assertIn("/pipeline", insiders_step)
        self.assertNotIn("same as VS Code", insiders_step)

    def test_progress_tracker_rows_reference_checklist_without_claiming_success(
        self,
    ) -> None:
        text = PLAN_MD.read_text(encoding="utf-8")
        row_9 = next(
            line for line in text.splitlines() if line.startswith("| 9 |")
        )
        row_10 = next(
            line for line in text.splitlines() if line.startswith("| 10 |")
        )
        self.assertIn("section 8", row_9)
        self.assertIn("section 8", row_10)
        for row in (row_9, row_10):
            self.assertIn("❌", row)
            self.assertNotIn("✅", row)
            self.assertFalse(
                re.search(r"\bDONE\b", row, re.IGNORECASE),
                msg=f"row claims completion: {row}",
            )

    def test_no_instruction_to_commit_the_token(self) -> None:
        section = _section_8(PLAN_MD.read_text(encoding="utf-8"))
        token_index = section.index("COPILOT_GITHUB_TOKEN")
        nearby = section[max(0, token_index - 400) : token_index + 400]
        # Only the explicit "do not commit" warning may mention committing;
        # there must be no affirmative instruction to store/commit the token.
        self.assertIn("never write it to a file that gets committed", nearby)
        self.assertNotIn("git add", nearby.lower())
        self.assertIn("export", nearby)
        self.assertIn("shell", nearby.lower())


if __name__ == "__main__":
    unittest.main()
