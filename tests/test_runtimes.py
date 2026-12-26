"""Unit tests for tools/schemas.py and tools/runtimes.py (Claude & Copilot adapters)."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.runtimes import (
    COPILOT_ROLE_TOOLS,
    ClaudeAdapter,
    CopilotAdapter,
    InfraError,
    RuntimeStoppedError,
    SessionBudgetExceeded,
)
from tools.schemas import (
    CHECKER_SCHEMA,
    SchemaValidationError,
    extract_json_object,
    validate_checker_output,
    validate_task_plan,
)

ROOT = Path(__file__).resolve().parents[1]


def _fake_proc(
    stdout: str = "", stderr: str = "", returncode: int = 0
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(["fake"], returncode, stdout, stderr)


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
            # Copilot unpacks itself into its cache; the sandbox refuses ~/Library/Caches.
            self.assertTrue(Path(env["COPILOT_CACHE_HOME"]).is_relative_to(meta_dir))
            self.assertTrue(Path(env["COPILOT_PKG_CACHE_HOME"]).is_relative_to(meta_dir))

    def test_claude_adapter_raises_session_budget_exceeded_with_cost(self) -> None:
        envelope = {"subtype": "error_max_budget_usd", "total_cost_usd": 0.81}
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp) / "work"
            work_dir.mkdir()
            meta_dir = Path(tmp) / "meta"
            adapter = ClaudeAdapter(project_root=ROOT, model="claude-sonnet-5", budget_usd=0.50)
            with patch(
                "tools.runtimes.run_sandboxed",
                return_value=_fake_proc(stdout=json.dumps(envelope)),
            ):
                with self.assertRaises(SessionBudgetExceeded) as ctx:
                    adapter.run_role(
                        role="developer", prompt="x", work_dir=work_dir, session_meta_dir=meta_dir
                    )
            self.assertIsInstance(ctx.exception, RuntimeStoppedError)
            self.assertEqual(ctx.exception.cost_usd, 0.81)

    def test_claude_adapter_unrelated_error_stays_infra_error(self) -> None:
        envelope = {"is_error": True, "result": "rate limit exceeded", "total_cost_usd": 0.05}
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp) / "work"
            work_dir.mkdir()
            meta_dir = Path(tmp) / "meta"
            adapter = ClaudeAdapter(project_root=ROOT, model="claude-sonnet-5", budget_usd=0.50)
            with patch(
                "tools.runtimes.run_sandboxed",
                return_value=_fake_proc(stdout=json.dumps(envelope)),
            ):
                with self.assertRaises(InfraError) as ctx:
                    adapter.run_role(
                        role="developer", prompt="x", work_dir=work_dir, session_meta_dir=meta_dir
                    )
            self.assertIsInstance(ctx.exception, RuntimeStoppedError)
            self.assertNotIsInstance(ctx.exception, SessionBudgetExceeded)

    def test_copilot_adapter_raises_session_budget_exceeded_on_credit_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp) / "work"
            work_dir.mkdir()
            meta_dir = Path(tmp) / "meta"
            adapter = CopilotAdapter(project_root=ROOT, model="claude-sonnet-4.5", max_credits=30)

            def _run_sandboxed(**kwargs: object) -> subprocess.CompletedProcess[str]:
                cmd = kwargs["cmd"]
                usage_file = Path(cmd[cmd.index("--usage-output-file") + 1])
                usage_file.write_text(
                    json.dumps({"totalPremiumRequestCost": 1.23}), encoding="utf-8"
                )
                return _fake_proc(
                    stderr="Error: --max-ai-credits limit of 30 reached", returncode=1
                )

            with patch("tools.runtimes.run_sandboxed", side_effect=_run_sandboxed):
                with self.assertRaises(SessionBudgetExceeded) as ctx:
                    adapter.run_role(
                        role="developer", prompt="x", work_dir=work_dir, session_meta_dir=meta_dir
                    )
            self.assertIsInstance(ctx.exception, RuntimeStoppedError)
            self.assertEqual(ctx.exception.cost_usd, 1.23)

    def test_copilot_adapter_ordinary_error_stays_plain_runtime_stopped_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work_dir = Path(tmp) / "work"
            work_dir.mkdir()
            meta_dir = Path(tmp) / "meta"
            adapter = CopilotAdapter(project_root=ROOT, model="claude-sonnet-4.5", max_credits=30)
            with patch(
                "tools.runtimes.run_sandboxed",
                return_value=_fake_proc(stderr="Error: something went wrong", returncode=1),
            ):
                with self.assertRaises(RuntimeStoppedError) as ctx:
                    adapter.run_role(
                        role="developer", prompt="x", work_dir=work_dir, session_meta_dir=meta_dir
                    )
            self.assertNotIsInstance(ctx.exception, SessionBudgetExceeded)


if __name__ == "__main__":
    unittest.main()


class CopilotToolNameTests(unittest.TestCase):
    """--available-tools takes Copilot's real tool names; a wrong name leaves no tool at all."""

    WRITES = {"apply_patch", "edit", "create"}
    SHELL = {"bash", "read_bash", "stop_bash"}

    def test_each_role_sees_real_tools_and_readers_stay_read_only(self) -> None:
        for role, (available, _allow, _deny) in COPILOT_ROLE_TOOLS.items():
            with self.subTest(role=role):
                seen = set(available)
                self.assertIn("view", seen)
                self.assertEqual(bool(seen & self.WRITES), role in {"developer", "advisor"})
                self.assertEqual(bool(seen & self.SHELL), role in {"developer", "tester"})
