"""Requirement -> Feature -> Story -> Task hierarchy: schema, build order and checkpoints."""

from __future__ import annotations

import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.test_pipeline import init_mini_repo
from tools.pipeline import MAX_FIX_TRIES, run_pipeline_continue, run_pipeline_start
from tools.runtimes import FakeRuntimeAdapter, RuntimeStoppedError
from tools.schemas import SchemaValidationError, validate_plan_tree

OK = {"passed": True, "summary": "ok", "issues": []}


def _task(order: int, scope: list[str], title: str = "Task") -> dict[str, Any]:
    return {
        "order": order,
        "title": f"{title} {order}",
        "goal": f"Do task {order}.",
        "acceptance_criteria": [f"{scope[0]} carries task {order}'s change."],
        "ui_check_required": False,
        "scope_paths": scope,
        "expected_test_changes": [],
        "assumptions": [],
        "plan_steps": [f"Touch {scope[0]}."],
    }


def _one_task_tree() -> dict[str, Any]:
    task = _task(1, ["mini_roll/data.py"])
    return {
        "title": "Add a note",
        "requirement": "Add a note to the knowledge data.",
        "features": [
            {
                "name": "Notes",
                "stories": [
                    {
                        "name": "Add the note",
                        "acceptance_criteria": task["acceptance_criteria"],
                        "tasks": [task],
                    }
                ],
            }
        ],
    }


def _append_note(path: Path, text: str) -> None:
    path.write_text(path.read_text(encoding="utf-8") + f"\n# {text}\n", encoding="utf-8")


class ValidatePlanTreeTests(unittest.TestCase):
    def test_accepts_a_well_formed_tree(self) -> None:
        tree = _one_task_tree()
        self.assertEqual(validate_plan_tree(tree), tree)

    def test_rejects_duplicate_order_values(self) -> None:
        tree = _one_task_tree()
        tree["features"][0]["stories"][0]["tasks"].append(_task(1, ["mini_roll/actions.py"]))
        with self.assertRaises(SchemaValidationError):
            validate_plan_tree(tree)

    def test_rejects_a_gap_in_order_values(self) -> None:
        tree = _one_task_tree()
        tree["features"][0]["stories"][0]["tasks"][0]["order"] = 3
        with self.assertRaises(SchemaValidationError):
            validate_plan_tree(tree)

    def test_rejects_a_story_with_no_acceptance_criteria(self) -> None:
        tree = _one_task_tree()
        tree["features"][0]["stories"][0]["acceptance_criteria"] = []
        with self.assertRaises(SchemaValidationError):
            validate_plan_tree(tree)

    def test_rejects_a_feature_with_no_stories(self) -> None:
        tree = _one_task_tree()
        tree["features"][0]["stories"] = []
        with self.assertRaises(SchemaValidationError):
            validate_plan_tree(tree)


class SingleTaskTreeMatchesFlatFlowTests(unittest.TestCase):
    def test_same_call_sequence_and_one_branch_delivery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))

            def dev_fn(work_dir: Path, call_num: int, resume: bool) -> dict[str, Any]:
                _append_note(work_dir / "mini_roll" / "data.py", "note")
                return {"text": "added"}

            fake = FakeRuntimeAdapter(
                planner_outputs=[_one_task_tree()],
                analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
                developer_fn=dev_fn,
                reviewer_outputs=[OK],
                tester_outputs=[OK],
            )
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                run_id = run_pipeline_start(repo_root=repo, adapter=fake, goal="note")["run_id"]
                done = run_pipeline_continue(repo, fake, run_id, decision_yes=True)

            self.assertEqual(done["status"], "DONE", done.get("findings"))
            self.assertEqual(
                [c["role"] for c in fake.calls],
                ["planner", "analyzer", "developer", "reviewer", "tester"],
            )
            steps = [
                line.split()[2].lower()
                for line in err.getvalue().splitlines()
                if "▶ started" in line
            ]
            self.assertEqual(
                steps, ["planner", "analyzer", "developer", "checks", "reviewer", "tester"]
            )
            branches = subprocess.run(
                ["git", "branch", "--list", done["branch"]],
                cwd=repo, capture_output=True, text=True, check=True,
            ).stdout
            self.assertIn(done["branch"], branches)


class TwoStoryTreeBuildOrderTests(unittest.TestCase):
    def test_task_two_sees_task_one_and_runs_exactly_two_reviewer_and_tester_calls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            seen_task_one_at_task_two: list[bool] = []

            def dev_fn(work_dir: Path, call_num: int, resume: bool) -> dict[str, Any]:
                data_py = work_dir / "mini_roll" / "data.py"
                if call_num == 1:
                    _append_note(data_py, "task1")
                else:
                    seen_task_one_at_task_two.append("# task1" in data_py.read_text("utf-8"))
                    _append_note(work_dir / "mini_roll" / "actions.py", "task2")
                return {"text": f"call {call_num}"}

            task1 = _task(1, ["mini_roll/data.py"])
            task2 = _task(2, ["mini_roll/actions.py"])
            tree = {
                "title": "Two stories",
                "requirement": "Carry two independent notes.",
                "features": [
                    {
                        "name": "Notes",
                        "stories": [
                            {
                                "name": "Story one",
                                "acceptance_criteria": task1["acceptance_criteria"],
                                "tasks": [task1],
                            },
                            {
                                "name": "Story two",
                                "acceptance_criteria": task2["acceptance_criteria"],
                                "tasks": [task2],
                            },
                        ],
                    }
                ],
            }
            fake = FakeRuntimeAdapter(
                planner_outputs=[tree],
                analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
                developer_fn=dev_fn,
                reviewer_outputs=[OK, OK],
                tester_outputs=[OK, OK],
            )
            with contextlib.redirect_stderr(io.StringIO()):
                run_id = run_pipeline_start(repo_root=repo, adapter=fake, goal="two")["run_id"]
                done = run_pipeline_continue(repo, fake, run_id, decision_yes=True)

            self.assertEqual(done["status"], "DONE", done.get("findings"))
            self.assertEqual(seen_task_one_at_task_two, [True])
            roles = [c["role"] for c in fake.calls]
            self.assertEqual(roles.count("reviewer"), 2)
            self.assertEqual(roles.count("tester"), 2)
            self.assertEqual(roles.count("developer"), 2)

            branches = subprocess.run(
                ["git", "branch", "--list", done["branch"]],
                cwd=repo, capture_output=True, text=True, check=True,
            ).stdout
            self.assertEqual(branches.count(done["branch"]), 1)
            show_data = subprocess.run(
                ["git", "show", f"{done['branch']}:practice-repo/mini_roll/data.py"],
                cwd=repo, capture_output=True, text=True, check=True,
            ).stdout
            show_actions = subprocess.run(
                ["git", "show", f"{done['branch']}:practice-repo/mini_roll/actions.py"],
                cwd=repo, capture_output=True, text=True, check=True,
            ).stdout
            self.assertIn("# task1", show_data)
            self.assertIn("# task2", show_actions)


class ProtectedPathAcrossWholeTreeTests(unittest.TestCase):
    def test_a_protected_path_only_in_task_two_stops_before_task_one_developer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            repo = init_mini_repo(Path(tmp))
            task1 = _task(1, ["tools/example_demo.py"])
            task2 = _task(2, [".claude/agents/x.md"])
            tree = {
                "title": "Repo change",
                "requirement": "Touch two files in the pipeline's own code.",
                "features": [
                    {
                        "name": "Feature",
                        "stories": [
                            {
                                "name": "Story",
                                "acceptance_criteria": ["Both files are touched."],
                                "tasks": [task1, task2],
                            }
                        ],
                    }
                ],
            }
            fake = FakeRuntimeAdapter(
                planner_outputs=[tree],
                analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
            )
            state = run_pipeline_start(
                repo_root=repo, adapter=fake, goal="repo change", target="repo",
                auto_approve=True,
            )
            self.assertEqual(state["status"], "STOPPED")
            self.assertIn(".claude/agents/x.md", state["stop_reason"])
            self.assertIn("2", state["stop_reason"])
            self.assertEqual([c["role"] for c in fake.calls], ["planner", "analyzer"])


class PlanSummaryBeforeGoTests(unittest.TestCase):
    def test_state_and_plan_md_show_counts_and_max_spend(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            repo = init_mini_repo(Path(tmp))
            task1 = _task(1, ["mini_roll/data.py"])
            task2 = _task(2, ["mini_roll/actions.py"])
            tree = {
                "title": "Multi task",
                "requirement": "Two independent notes.",
                "features": [
                    {
                        "name": "Notes",
                        "stories": [
                            {
                                "name": "Story one",
                                "acceptance_criteria": task1["acceptance_criteria"],
                                "tasks": [task1],
                            },
                            {
                                "name": "Story two",
                                "acceptance_criteria": task2["acceptance_criteria"],
                                "tasks": [task2],
                            },
                        ],
                    }
                ],
            }
            fake = FakeRuntimeAdapter(
                planner_outputs=[tree],
                analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
            )
            state = run_pipeline_start(
                repo_root=repo, adapter=fake, goal="multi", max_task_usd=12.5
            )
            self.assertEqual(state["status"], "WAITING_FOR_GO")
            self.assertEqual(
                state["plan_summary"],
                {"features": 1, "stories": 2, "tasks": 2, "max_task_usd": 12.5},
            )
            run_dir = repo / "pipeline-runs" / "developer" / state["run_id"]
            plan_md = (run_dir / "plan.md").read_text(encoding="utf-8")
            self.assertIn("1 feature(s)", plan_md)
            self.assertIn("2 task(s)", plan_md)
            self.assertIn("$12.50", plan_md)


class StoppedTaskResumeTests(unittest.TestCase):
    def test_continue_resumes_at_first_unfinished_task_without_redoing_earlier_ones(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))

            def dev_fn(work_dir: Path, call_num: int, resume: bool) -> dict[str, Any]:
                if call_num == 1:
                    _append_note(work_dir / "mini_roll" / "data.py", "task1")
                    return {"text": "task1 done"}
                if call_num == 2:
                    _append_note(work_dir / "mini_roll" / "actions.py", "task2")
                    raise RuntimeStoppedError("agent_error (developer): error_max_budget_usd")
                _append_note(work_dir / "mini_roll" / "engine.py", "task3")
                return {"text": "task3 done"}

            tasks = [
                _task(1, ["mini_roll/data.py"]),
                _task(2, ["mini_roll/actions.py"]),
                _task(3, ["mini_roll/engine.py"]),
            ]
            tree = {
                "title": "Three tasks",
                "requirement": "Carry three independent notes.",
                "features": [
                    {
                        "name": "Notes",
                        "stories": [
                            {
                                "name": "One story, three tasks",
                                "acceptance_criteria": ["Every file carries its note."],
                                "tasks": tasks,
                            }
                        ],
                    }
                ],
            }
            fake = FakeRuntimeAdapter(
                planner_outputs=[tree],
                analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
                developer_fn=dev_fn,
                reviewer_outputs=[OK],
                tester_outputs=[OK],
            )
            with contextlib.redirect_stderr(io.StringIO()):
                stopped = run_pipeline_start(
                    repo_root=repo, adapter=fake, goal="three", auto_approve=True
                )
                self.assertEqual(stopped["status"], "STOPPED")
                self.assertEqual(stopped["current_task_index"], 1)
                # Task 1's Developer call (call_num 1) plus task 2's first, stopped attempt
                # (call_num 2, recorded even though it raised) -- never task 1's Developer again.
                self.assertEqual(
                    [c["role"] for c in fake.calls],
                    ["planner", "analyzer", "developer", "developer"],
                )

                done = run_pipeline_continue(repo, fake, stopped["run_id"], decision_yes=True)

            self.assertEqual(done["status"], "DONE", done.get("findings"))
            roles = [c["role"] for c in fake.calls]
            # Task 2's saved partial work is checked directly on --continue (no 3rd Developer
            # call for it); only task 3 gets a fresh Developer call after that.
            self.assertEqual(roles.count("developer"), 3)
            self.assertEqual(roles.count("reviewer"), 1)
            self.assertEqual(roles.count("tester"), 1)

            show_data = subprocess.run(
                ["git", "show", f"{done['branch']}:practice-repo/mini_roll/data.py"],
                cwd=repo, capture_output=True, text=True, check=True,
            ).stdout
            show_actions = subprocess.run(
                ["git", "show", f"{done['branch']}:practice-repo/mini_roll/actions.py"],
                cwd=repo, capture_output=True, text=True, check=True,
            ).stdout
            show_engine = subprocess.run(
                ["git", "show", f"{done['branch']}:practice-repo/mini_roll/engine.py"],
                cwd=repo, capture_output=True, text=True, check=True,
            ).stdout
            self.assertIn("# task1", show_data)
            self.assertIn("# task2", show_actions)
            self.assertIn("# task3", show_engine)


class StoryNeverPassesReviewerStopsWholeRunTests(unittest.TestCase):
    def test_reviewer_failing_every_try_stops_the_run_and_leaves_the_story_pending(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            repo = init_mini_repo(Path(tmp))
            bad = {
                "passed": False,
                "summary": "never satisfied",
                "issues": [
                    {
                        "kind": "missed-requirement",
                        "message": "still wrong",
                        "location": "mini_roll/data.py",
                    }
                ],
            }

            def dev_fn(work_dir: Path, call_num: int, resume: bool) -> dict[str, Any]:
                _append_note(work_dir / "mini_roll" / "data.py", "note")
                return {"text": f"attempt {call_num}"}

            task = _task(1, ["mini_roll/data.py"])
            tree = {
                "title": "Never satisfied",
                "requirement": "A story whose Reviewer never passes.",
                "features": [
                    {
                        "name": "Feature",
                        "stories": [
                            {
                                "name": "Story",
                                "acceptance_criteria": task["acceptance_criteria"],
                                "tasks": [task],
                            }
                        ],
                    }
                ],
            }
            fake = FakeRuntimeAdapter(
                planner_outputs=[tree],
                analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
                developer_fn=dev_fn,
                reviewer_outputs=[bad] * MAX_FIX_TRIES,
            )
            run_id = run_pipeline_start(repo_root=repo, adapter=fake, goal="never")["run_id"]
            stopped = run_pipeline_continue(repo, fake, run_id, decision_yes=True)

            self.assertEqual(stopped["status"], "STOPPED")
            self.assertIn(f"max_fix_tries_exhausted ({MAX_FIX_TRIES})", stopped["stop_reason"])
            self.assertIn("1", stopped["stop_reason"])  # names the offending task
            self.assertIsNone(stopped.get("branch"))

            roles = [c["role"] for c in fake.calls]
            self.assertEqual(roles.count("developer"), MAX_FIX_TRIES)
            self.assertEqual(roles.count("reviewer"), MAX_FIX_TRIES)
            self.assertEqual(roles.count("tester"), 0)

            kinds = [f["kind"] for f in stopped["findings"]]
            self.assertEqual(kinds.count("missed-requirement"), MAX_FIX_TRIES)

            # Never marked done: the story and its feature are left pending, not completed.
            node_status = stopped["node_status"]
            self.assertNotEqual(node_status.get("task:1"), "done")
            self.assertNotEqual(node_status.get("story:0:0"), "done")
            self.assertNotEqual(node_status.get("feature:0"), "done")
            self.assertEqual(stopped["current_task_index"], 0)


if __name__ == "__main__":
    unittest.main()
