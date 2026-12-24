"""Unit tests for tools/schemas.py and tools/runtimes.py (Claude & Copilot adapters)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tools.runtimes import ClaudeAdapter, CopilotAdapter
from tools.schemas import (
    CHECKER_SCHEMA,
    SchemaValidationError,
    extract_json_object,
    validate_checker_output,
    validate_task_plan,
)

ROOT = Path(__file__).resolve().parents[1]


class SchemaAndRuntimeAdapterTests(unittest.TestCase):
    def test_checker_schema_rejects_unknown_issue_kind(self) -> None:
        valid = {
            "passed": False,
            "summary": "Missing confirmation step",
            "issues": [
                {
                    "kind": "missing-confirmation",
                    "message": "Rate updated immediately without asking user.",
                    "location": "mini_roll/engine.py",
                }
            ],
        }
        self.assertEqual(validate_checker_output(valid)["passed"], False)

        invalid = {
            "passed": False,
            "summary": "Bad kind",
            "issues": [{"kind": "invented-kind", "message": "oops", "location": "x.py"}],
        }
        with self.assertRaises(SchemaValidationError):
            validate_checker_output(invalid)

    def test_task_plan_validation_requires_criteria_and_scope(self) -> None:
        with self.assertRaises(SchemaValidationError):
            validate_task_plan({"title": "Incomplete"})

    def test_extract_json_object_handles_fenced_and_raw_json(self) -> None:
        raw = (
            "Here is the result:\n```json\n"
            '{"passed": true, "summary": "clean", "issues": []}\n```'
        )
        parsed = extract_json_object(raw)
        self.assertTrue(parsed["passed"])

    def test_claude_adapter_builds_isolated_readonly_reviewer_command(self) -> None:
        adapter = ClaudeAdapter(project_root=ROOT, model="claude-sonnet-5", budget_usd=0.50)
        cmd = adapter.build_command(
            role="reviewer",
            prompt="Review the diff.",
            session_id="11111111-1111-1111-1111-111111111111",
            resume=False,
            playbook_text=None,
            json_schema=CHECKER_SCHEMA,
        )
        self.assertIn("--model", cmd)
        self.assertEqual(cmd[cmd.index("--model") + 1], "claude-sonnet-5")
        self.assertIn("--session-id", cmd)
        self.assertIn("--strict-mcp-config", cmd)
        self.assertIn("--json-schema", cmd)

        # Reviewer must only receive read-only tools and explicitly disallow write/shell/web
        self.assertIn("--tools", cmd)
        self.assertEqual(cmd[cmd.index("--tools") + 1], "Read,Grep,Glob")
        self.assertIn("--disallowedTools", cmd)
        disallowed = cmd[cmd.index("--disallowedTools") + 1]
        for forbidden in ("Edit", "Write", "Bash", "WebFetch", "WebSearch"):
            self.assertIn(forbidden, disallowed)

    def test_claude_adapter_injects_playbook_for_developer_and_supports_resume(self) -> None:
        adapter = ClaudeAdapter(project_root=ROOT, model="claude-sonnet-5", budget_usd=0.75)
        cmd = adapter.build_command(
            role="developer",
            prompt="Fix issue.",
            session_id="22222222-2222-2222-2222-222222222222",
            resume=True,
            playbook_text="# Custom Playbook Rule XYZ",
            json_schema=None,
        )
        self.assertIn("--resume", cmd)
        self.assertNotIn("--session-id", cmd)
        sys_prompt = cmd[cmd.index("--append-system-prompt") + 1]
        self.assertIn("Custom Playbook Rule XYZ", sys_prompt)

    def test_copilot_adapter_writes_isolated_agent_and_readonly_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            meta_dir = Path(tmp)
            adapter = CopilotAdapter(project_root=ROOT, model="claude-sonnet-4.5", max_credits=30)
            cmd, env, usage_file = adapter.prepare_invocation(
                role="reviewer",
                prompt="Review the workspace.",
                session_id="33333333-3333-3333-3333-333333333333",
                resume=False,
                playbook_text=None,
                session_meta_dir=meta_dir,
            )
            copilot_home = Path(env["COPILOT_HOME"])
            agent_file = copilot_home / "agents" / "pipeline-reviewer.agent.md"
            self.assertTrue(agent_file.is_file())
            agent_content = agent_file.read_text(encoding="utf-8")
            self.assertIn("tools: [read, search]", agent_content)
            self.assertIn("strict-tools-list: true", agent_content)

            joined = " ".join(cmd)
            self.assertIn("--agent pipeline-reviewer", joined)
            self.assertIn("--no-custom-instructions", cmd)
            self.assertIn("--disable-builtin-mcps", cmd)
            self.assertIn("--excluded-tools=store_memory,vote_memory", cmd)
            self.assertIn("--deny-tool", cmd)
            self.assertEqual(usage_file.parent, meta_dir)


if __name__ == "__main__":
    unittest.main()
