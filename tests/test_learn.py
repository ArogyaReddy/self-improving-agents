"""Unit tests for tools/learn.py (Advisor rule proposals and role-rule injection)."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tools.learn import approve_rule, propose_rule, reject_rule
from tools.runtimes import ClaudeAdapter, FakeRuntimeAdapter
from tools.schemas import SchemaValidationError

ROOT = Path(__file__).resolve().parents[1]
TASK_PLAN = {"title": "Example task", "goal": "Do the thing."}


def setup_repo(tmp_dir: Path) -> Path:
    repo = tmp_dir / "repo"
    (repo / "pipeline" / "agents").mkdir(parents=True)
    for name in ("pipeline-planner.md", "pipeline-developer.md", "pipeline-advisor.md"):
        shutil.copy2(ROOT / "pipeline" / "agents" / name, repo / "pipeline" / "agents" / name)
    return repo


class ProposeRuleTests(unittest.TestCase):
    def test_returns_validated_proposal_and_workspace_holds_only_three_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = setup_repo(Path(tmp))
            seen_files: list[str] = []

            def advisor_fn(work_dir: Path) -> dict[str, Any]:
                seen_files.extend(sorted(p.name for p in work_dir.iterdir()))
                self.assertIn("the miss", (work_dir / "miss.md").read_text(encoding="utf-8"))
                return {
                    "summary": "Add a confirmation check",
                    "rationale": "The miss slipped through with no confirmation step.",
                    "role": "developer",
                    "rule": "Always confirm before changing a stored rate.",
                }

            adapter = FakeRuntimeAdapter(advisor_fn=advisor_fn)
            proposal = propose_rule(repo, adapter, "the miss happened", TASK_PLAN)

            self.assertEqual(seen_files, ["miss.md", "rules.md", "task.json"])
            self.assertEqual(proposal["role"], "developer")
            self.assertEqual(proposal["rule"], "Always confirm before changing a stored rate.")

    def test_invalid_proposal_role_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = setup_repo(Path(tmp))

            def advisor_fn(work_dir: Path) -> dict[str, Any]:
                return {
                    "summary": "s",
                    "rationale": "r",
                    "role": "reviewer",
                    "rule": "Some rule.",
                }

            adapter = FakeRuntimeAdapter(advisor_fn=advisor_fn)
            with self.assertRaises(SchemaValidationError):
                propose_rule(repo, adapter, "a miss", TASK_PLAN)

    def test_invalid_proposal_multiline_or_too_long_rule_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = setup_repo(Path(tmp))

            def multiline_fn(work_dir: Path) -> dict[str, Any]:
                return {
                    "summary": "s",
                    "rationale": "r",
                    "role": "tester",
                    "rule": "line one\nline two",
                }

            adapter = FakeRuntimeAdapter(advisor_fn=multiline_fn)
            with self.assertRaises(SchemaValidationError):
                propose_rule(repo, adapter, "a miss", TASK_PLAN)

            def too_long_fn(work_dir: Path) -> dict[str, Any]:
                return {
                    "summary": "s",
                    "rationale": "r",
                    "role": "tester",
                    "rule": "x" * 301,
                }

            adapter2 = FakeRuntimeAdapter(advisor_fn=too_long_fn)
            with self.assertRaises(SchemaValidationError):
                propose_rule(repo, adapter2, "a miss", TASK_PLAN)

    def test_next_proposal_workspace_contains_the_rejected_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = setup_repo(Path(tmp))
            reject_rule(repo, "tester", "A previously rejected rule.")

            seen_rules_md = {}

            def advisor_fn(work_dir: Path) -> dict[str, Any]:
                seen_rules_md["text"] = (work_dir / "rules.md").read_text(encoding="utf-8")
                return {
                    "summary": "s",
                    "rationale": "r",
                    "role": "tester",
                    "rule": "A different new rule.",
                }

            adapter = FakeRuntimeAdapter(advisor_fn=advisor_fn)
            propose_rule(repo, adapter, "a miss", TASK_PLAN)
            self.assertIn("A previously rejected rule.", seen_rules_md["text"])


class ApproveRejectRuleTests(unittest.TestCase):
    def test_approved_rule_appears_only_in_its_own_role_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = setup_repo(Path(tmp))
            approve_rule(repo, "developer", "Always confirm before changing a stored rate.")

            adapter = ClaudeAdapter(project_root=repo, model="claude-sonnet-5")
            dev_prompt = adapter.build_system_prompt("developer", None)
            planner_prompt = adapter.build_system_prompt("planner", None)

            self.assertIn("Always confirm before changing a stored rate.", dev_prompt)
            self.assertNotIn("Always confirm before changing a stored rate.", planner_prompt)

    def test_approving_the_same_rule_twice_writes_it_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = setup_repo(Path(tmp))
            approve_rule(repo, "developer", "Always confirm before changing a stored rate.")
            path = approve_rule(repo, "developer", "Always confirm before changing a stored rate.")

            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines.count("Always confirm before changing a stored rate."), 1)

    def test_rejected_rule_is_logged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = setup_repo(Path(tmp))
            path = reject_rule(repo, "planner", "Never propose this.")
            self.assertIn("Never propose this.", path.read_text(encoding="utf-8"))
            self.assertIn("planner", path.read_text(encoding="utf-8"))

    def test_failure_cases_reject_and_write_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = setup_repo(Path(tmp))

            with self.assertRaises(SchemaValidationError):
                approve_rule(repo, "reviewer", "Some rule.")
            with self.assertRaises(SchemaValidationError):
                approve_rule(repo, "unknown", "Some rule.")
            with self.assertRaises(SchemaValidationError):
                approve_rule(repo, "developer", "line one\nline two")
            with self.assertRaises(SchemaValidationError):
                approve_rule(repo, "developer", "x" * 301)
            with self.assertRaises(SchemaValidationError):
                reject_rule(repo, "reviewer", "Some rule.")

            self.assertFalse((repo / "pipeline" / "rules").is_dir())
            self.assertFalse((repo / "pipeline-rejected-changes").is_dir())


if __name__ == "__main__":
    unittest.main()
