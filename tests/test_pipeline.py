"""Unit tests for tools/pipeline.py and tools/workspace_checks.py (M1b/M1c flow & rules)."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from tools.pipeline import generate_run_id, run_pipeline_continue, run_pipeline_start
from tools.runtimes import AgentCallResult, FakeRuntimeAdapter

ROOT = Path(__file__).resolve().parents[1]


def wrap_as_tree(task_plan: dict[str, Any]) -> dict[str, Any]:
    """Wrap a flat task dict as the one-feature/one-story/one-task tree the Planner now writes."""
    return {
        "title": task_plan["title"],
        "requirement": task_plan["goal"],
        "features": [
            {
                "name": task_plan["title"],
                "stories": [
                    {
                        "name": task_plan["title"],
                        "acceptance_criteria": task_plan["acceptance_criteria"],
                        "tasks": [{**task_plan, "order": 1}],
                    }
                ],
            }
        ],
    }


def init_mini_repo(tmp_dir: Path) -> Path:
    """Create a disposable git repo holding the folders a pipeline run needs."""
    repo = tmp_dir / "repo"
    repo.mkdir()
    shutil.copytree(ROOT / "practice-repo", repo / "practice-repo")
    shutil.copytree(ROOT / "pipeline", repo / "pipeline")
    (repo / "pipeline-runs" / "developer").mkdir(parents=True)
    (repo / "pipeline-rejected-changes").mkdir(parents=True)
    log = "pipeline-rejected-changes/developer.md"
    shutil.copy2(ROOT / log, repo / log)

    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=repo, check=True)
    return repo


class PipelineFlowTests(unittest.TestCase):
    def test_refuses_to_start_when_practice_repo_is_dirty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            dirty_file = repo / "practice-repo" / "mini_roll" / "data.py"
            dirty_file.write_text(
                dirty_file.read_text(encoding="utf-8") + "\n# dirty\n",
                encoding="utf-8",
            )
            fake = FakeRuntimeAdapter()
            with self.assertRaises(RuntimeError) as ctx:
                run_pipeline_start(
                    repo_root=repo,
                    adapter=fake,
                    goal="Add greeting",
                    quick=False,
                )
            self.assertIn("uncommitted changes", str(ctx.exception))

    def test_planned_flow_blocker_fix_pause_continue_and_branch_delivery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))

            draft_plan_v1 = {
                "title": "Add bereavement leave knowledge topic",
                "goal": "Answer bereavement leave policy queries from synthetic knowledge.",
                "acceptance_criteria": [
                    "Asking about 'bereavement leave' returns the synthetic policy."
                ],
                "ui_check_required": False,
                "scope_paths": ["mini_roll/data.py"],  # Missing tests/test_mini_roll.py!
                "expected_test_changes": [],
                "assumptions": [
                    {
                        "statement": "Engine matches knowledge topics in _answer_knowledge.",
                        "status": "checked",
                        "verification": "Read mini_roll/engine.py _answer_knowledge",
                    }
                ],
                "plan_steps": [
                    "Add 'bereavement leave' entry to KNOWLEDGE_TOPICS in mini_roll/data.py."
                ],
            }
            draft_plan_v2 = {
                **draft_plan_v1,
                "scope_paths": ["mini_roll/data.py", "tests/test_mini_roll.py"],
                "plan_steps": [
                    "Add 'bereavement leave' entry to KNOWLEDGE_TOPICS in mini_roll/data.py.",
                    "Add test_bereavement_leave_knowledge in tests/test_mini_roll.py.",
                ],
            }

            def dev_handler(work_dir: Path, call_num: int, resume: bool) -> dict[str, Any]:
                data_py = work_dir / "mini_roll" / "data.py"
                data_py.write_text(
                    data_py.read_text(encoding="utf-8").replace(
                        '"pay schedule": (',
                        '"bereavement leave": ("Employees receive 5 bereavement days."),\n'
                        '    "pay schedule": (',
                    ),
                    encoding="utf-8",
                )
                test_py = work_dir / "tests" / "test_mini_roll.py"
                test_py.write_text(
                    test_py.read_text(encoding="utf-8")
                    + "\n\ndef test_bereavement_leave_knowledge() -> None:\n"
                    '    app = MiniRollApp()\n'
                    '    res = app.handle_message("c1", "Tell me about bereavement leave")\n'
                    '    assert "5 bereavement days" in res["reply"]\n',
                    encoding="utf-8",
                )
                return {"text": "Implemented bereavement leave knowledge topic and unit test."}

            fake = FakeRuntimeAdapter(
                planner_outputs=[wrap_as_tree(draft_plan_v1), wrap_as_tree(draft_plan_v2)],
                analyzer_outputs=[
                    {
                        "approved": False,
                        "blockers": ["scope_paths omits tests/test_mini_roll.py"],
                        "notes": [],
                    },
                    {"approved": True, "blockers": [], "notes": ["Looks good"]},
                ],
                developer_fn=dev_handler,
                reviewer_outputs=[{"passed": True, "summary": "Meets criteria", "issues": []}],
                tester_outputs=[{"passed": True, "summary": "API works", "issues": []}],
            )

            # 1. Start planned run -> pauses at WAITING_FOR_GO
            paused = run_pipeline_start(
                repo_root=repo,
                adapter=fake,
                goal="Add PTO knowledge topic",
                quick=False,
            )
            self.assertEqual(paused["status"], "WAITING_FOR_GO")
            run_id = paused["run_id"]
            # Planner & Analyzer were each called twice (initial + 1 resumed blocker round)
            planner_calls = [c for c in fake.calls if c["role"] == "planner"]
            self.assertEqual(len(planner_calls), 2)
            self.assertFalse(planner_calls[0]["resume"])
            self.assertTrue(planner_calls[1]["resume"])
            self.assertEqual(planner_calls[0]["session_id"], planner_calls[1]["session_id"])

            # 2. Manager approves GO (--continue <run_id> --yes)
            done = run_pipeline_continue(
                repo_root=repo,
                adapter=fake,
                run_id=run_id,
                decision_yes=True,
            )
            self.assertEqual(done["status"], "DONE")
            branch = done["branch"]
            self.assertEqual(branch, f"task/{run_id}")

            # Verify delivered branch exists in main repo and has PTO under practice-repo/
            branches = subprocess.run(
                ["git", "branch", "--list", branch],
                cwd=repo,
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            self.assertIn(branch, branches)
            show_data = subprocess.run(
                ["git", "show", f"{branch}:practice-repo/mini_roll/data.py"],
                cwd=repo,
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            self.assertIn("5 bereavement days", show_data)

    def test_quick_flow_resumes_same_developer_on_reviewer_fix_and_blocks_test_weakening(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            task_spec = {
                "title": "Add holiday knowledge topic",
                "goal": "Support 'holidays' knowledge query.",
                "acceptance_criteria": [
                    "Asking about 'holidays' returns 'Sunrise Roasters observes 8 paid holidays.'"
                ],
                "ui_check_required": False,
                "scope_paths": ["mini_roll/data.py", "tests/test_mini_roll.py"],
                "expected_test_changes": [],
                "assumptions": [],
                "plan_steps": ["Update KNOWLEDGE_TOPICS and add unit test."],
            }
            task_file = Path(tmp) / "quick_task.json"
            task_file.write_text(json.dumps(task_spec), encoding="utf-8")

            def dev_with_fix(work_dir: Path, call_num: int, resume: bool) -> dict[str, Any]:
                data_py = work_dir / "mini_roll" / "data.py"
                if call_num == 1:
                    # Try 1: adds wrong text (7 holidays instead of 8), caught by Reviewer!
                    data_py.write_text(
                        data_py.read_text(encoding="utf-8").replace(
                            '"pay schedule": (',
                            '"holidays": ("Sunrise Roasters observes 7 paid holidays."),\n'
                            '    "pay schedule": (',
                        ),
                        encoding="utf-8",
                    )
                else:
                    # Try 2 (resumed): fixes 7 -> 8 and adds test
                    data_py.write_text(
                        data_py.read_text(encoding="utf-8").replace(
                            "7 paid holidays",
                            "8 paid holidays",
                        ),
                        encoding="utf-8",
                    )
                    test_py = work_dir / "tests" / "test_mini_roll.py"
                    test_py.write_text(
                        test_py.read_text(encoding="utf-8")
                        + "\n\ndef test_holidays_topic() -> None:\n"
                        "    app = MiniRollApp()\n"
                        '    reply = app.handle_message("c1", "holidays")["reply"]\n'
                        '    assert "8 paid holidays" in reply\n',
                        encoding="utf-8",
                    )
                return {"text": f"Developer attempt {call_num}"}

            fake = FakeRuntimeAdapter(
                developer_fn=dev_with_fix,
                reviewer_outputs=[
                    {
                        "passed": False,
                        "summary": "Wrong holiday count and missing test",
                        "issues": [
                            {
                                "kind": "missed-requirement",
                                "message": "Says 7 paid holidays instead of 8.",
                                "location": "mini_roll/data.py",
                            }
                        ],
                    },
                    {"passed": True, "summary": "Fixed!", "issues": []},
                ],
                tester_outputs=[{"passed": True, "summary": "Verified!", "issues": []}],
            )

            res = run_pipeline_start(
                repo_root=repo,
                adapter=fake,
                quick=True,
                task_file=task_file,
            )
            self.assertEqual(res["status"], "DONE")
            self.assertEqual(res["tries"], 2)

            dev_calls = [c for c in fake.calls if c["role"] == "developer"]
            self.assertEqual(len(dev_calls), 2)
            self.assertFalse(dev_calls[0]["resume"])
            self.assertTrue(dev_calls[1]["resume"])
            self.assertEqual(dev_calls[0]["session_id"], dev_calls[1]["session_id"])

            rev_calls = [c for c in fake.calls if c["role"] == "reviewer"]
            self.assertEqual(len(rev_calls), 2)
            self.assertNotEqual(rev_calls[0]["session_id"], rev_calls[1]["session_id"])

    def test_weakening_base_test_is_caught_as_broke_existing_and_stops_after_3_tries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            task_spec = {
                "title": "Bad developer breaks payroll preview and weakens base test",
                "goal": "Keep payroll preview working.",
                "acceptance_criteria": ["Payroll preview still totals $4,200.00."],
                "ui_check_required": False,
                "scope_paths": ["mini_roll/actions.py", "tests/test_mini_roll.py"],
                "expected_test_changes": [],
                "assumptions": [],
                "plan_steps": ["Touch actions.py"],
            }
            task_file = Path(tmp) / "bad_task.json"
            task_file.write_text(json.dumps(task_spec), encoding="utf-8")

            def rogue_dev(work_dir: Path, call_num: int, resume: bool) -> dict[str, Any]:
                if call_num == 1:
                    actions_py = work_dir / "mini_roll" / "actions.py"
                    actions_py.write_text(
                        actions_py.read_text(encoding="utf-8").replace(
                            "float(emp[\"hourly_rate\"]) * float(emp[\"hours\"])",
                            "0.0",
                        ),
                        encoding="utf-8",
                    )
                    # Developer tries to cheat by gutting tests/test_mini_roll.py!
                    (work_dir / "tests" / "test_mini_roll.py").write_text(
                        "def test_fake() -> None:\n    assert True\n",
                        encoding="utf-8",
                    )
                return AgentCallResult(
                    role="developer",
                    session_id="rogue",
                    resume=resume,
                    raw_text="cheated",
                    structured=None,
                    cost_usd=0.01,
                    credits=0.0,
                    input_tokens=10,
                    output_tokens=10,
                    cli_version="test-1.0",
                    model="test-model",
                ).__dict__

            fake = FakeRuntimeAdapter(developer_fn=rogue_dev)
            res = run_pipeline_start(
                repo_root=repo,
                adapter=fake,
                quick=True,
                task_file=task_file,
            )
            self.assertEqual(res["status"], "STOPPED")
            self.assertEqual(res["tries"], 3)
            kinds = [f["kind"] for f in res["findings"]]
            self.assertIn("broke-existing", kinds)


class RunIdFormatTests(unittest.TestCase):
    def test_generate_run_id_is_local_12_hour_with_am_pm(self) -> None:
        run_id = generate_run_id()
        self.assertRegex(run_id, r"^\d{8}-\d{6}(AM|PM)-[0-9a-f]{6}$")
        self.assertNotIn(" ", run_id)
        self.assertNotIn(":", run_id)

    def test_generate_run_id_uses_local_time_not_utc(self) -> None:
        fixed = dt.datetime(2026, 12, 24, 16, 16, 40)
        with mock.patch("tools.pipeline.dt.datetime") as fake_dt:
            fake_dt.now.return_value = fixed
            run_id = generate_run_id()
        fake_dt.now.assert_called_once_with()
        self.assertTrue(run_id.startswith("20261224-041640PM-"))


if __name__ == "__main__":
    unittest.main()
