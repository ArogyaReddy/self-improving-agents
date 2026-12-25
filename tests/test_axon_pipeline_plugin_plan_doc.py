"""Unit tests locking in the required content of docs/05-axon-pipeline-plugin-plan.md."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "05-axon-pipeline-plugin-plan.md"


class AxonPipelinePluginPlanDocTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = DOC.read_text(encoding="utf-8")

    def test_doc_exists(self) -> None:
        self.assertTrue(DOC.is_file())

    def test_required_section_headings_present(self) -> None:
        for heading in (
            "## 1. Decisions already made",
            "## 2. What is reused unchanged",
            "## 3. What must change",
            "## 4. Language-independent process vs. per-project check commands",
            "## 5. Offline checks without cloud credentials",
            "## 6. Bedrock auth, egress and sandbox reads",
            "## 7. Protected files requiring a human-supervised session",
            "## 8. How each role works on an unfamiliar repo",
            "## 9. Improvement loop and benchmark per project",
            "## 10. Build phases",
            "## 11. Risks",
            "## 12. Open questions",
        ):
            self.assertIn(heading, self.text)

    def test_manager_decisions_restated(self) -> None:
        for term in (
            "Bedrock",
            "Aurora DSQL",
            "GraphQL",
            "CloudWatch",
            "OpenAPI",
            "conversation-event",
            "Arize",
            "local LLM",
            "plan",
            "tdd",
            "verify",
            "reviewer",
            "verifier",
            ".axon/config.json",
            "~/.axon/pipeline/<project>/",
        ):
            self.assertIn(term, self.text)

    def test_what_must_change_names_real_files(self) -> None:
        for term in (
            "tools/prompts.py",
            "REPO_CONTEXT",
            "mini_roll/",
            "pipeline/skills/developer-playbook/SKILL.md",
            "pipeline/agents/pipeline-developer.md",
            "pipeline/agents/pipeline-planner.md",
            "tests/test_mini_roll.py",
            "RISKY_PATHS",
            "WEB_SUFFIXES",
            "DOCS_WANTED",
            "lite_task",
            "changes_web_page",
            "tools/workspace_checks.py",
            "PYTEST_CMD",
            "RUFF_BIN",
            "EDITABLE_TOP",
            "PROTECTED_STEMS",
            "test_*.py",
            "tools/sandbox_profile.py",
            "ENV_ROOT",
            "MODEL_AUTH_VARS",
            "SECRET_NAME",
            "build_clean_env",
            "tools/egress_proxy.py",
            "CLAUDE_HOSTS",
            "COPILOT_HOSTS",
            "tools/runtimes.py",
            "ClaudeAdapter.run_role",
            "EgressProxy(CLAUDE_HOSTS",
            "CLAUDE_CODE_OAUTH_TOKEN",
            "ANTHROPIC_API_KEY",
            "pipeline-checks/",
            "pipeline-runs/",
            "pipeline-rejected-changes/",
            ".claude/settings.json",
            ".claude/hooks/guard-checks.sh",
        ):
            self.assertIn(term, self.text)

    def test_bedrock_section_names_concrete_gaps(self) -> None:
        for term in (
            "AWS_SECRET_ACCESS_KEY",
            "_KEY$",
            "run_confined",
            "build_check_profile",
        ):
            self.assertIn(term, self.text)

    def test_protected_files_section_names_precedent(self) -> None:
        for term in (
            "pipeline/agents/pipeline-reviewer.md",
            "tools/checksum.py",
            "tools/decide.py",
        ):
            self.assertIn(term, self.text)

    def test_build_phases_table_has_at_least_four_rows(self) -> None:
        table_start = self.text.index("## 10. Build phases")
        table_end = self.text.index("## 11. Risks")
        table_text = self.text[table_start:table_end]
        done_when_rows = [
            line
            for line in table_text.splitlines()
            if line.startswith("|") and "Done when" not in line and "---" not in line
        ]
        self.assertGreaterEqual(len(done_when_rows), 4)

    def test_open_questions_present(self) -> None:
        for term in (
            "axon marketplace repo",
            ".axon/config.json",
            "Bedrock authentication",
            "Copilot",
            "non-web",
        ):
            self.assertIn(term, self.text)


if __name__ == "__main__":
    unittest.main()
