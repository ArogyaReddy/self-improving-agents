"""ISS-0038: the flat and tree build phases share one attempt loop (`_run_attempt_loop`).

Proves `_execute_build_phase` and `_execute_tree_build_phase` both go through the same
Developer / script-checks / scope-wait / Reviewer / Tester retry sequence, with every retry,
scope-wait, review-scope and stop behaviour unchanged for both the flat and tree task paths.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from tests.test_pipeline import init_mini_repo, wrap_as_tree
from tests.test_pipeline_progress import FLAT_PLAN, PLAN, add_note
from tests.test_scope_checkpoint import add_note_and_extra
from tools import pipeline
from tools.pipeline import run_pipeline_continue, run_pipeline_start
from tools.runtimes import FakeRuntimeAdapter

OK = {"passed": True, "summary": "ok", "issues": []}

BAD_TASK = {
    "title": "Zero out payroll by mistake",
    "goal": "Keep payroll preview working.",
    "acceptance_criteria": ["Payroll preview still totals $4,200.00."],
    "ui_check_required": False,
    "scope_paths": ["mini_roll/actions.py"],
    "expected_test_changes": [],
    "assumptions": [],
    "plan_steps": ["Touch actions.py"],
}


def break_payroll(work_dir: Path, call_num: int, resume: bool) -> dict[str, Any]:
    """Breaks an existing test every attempt, so script checks never pass."""
    actions_py = work_dir / "mini_roll" / "actions.py"
    actions_py.write_text(
        actions_py.read_text(encoding="utf-8").replace(
            'float(emp["hourly_rate"]) * float(emp["hours"])', "0.0"
        ),
        encoding="utf-8",
    )
    return {"text": f"attempt {call_num}"}


def flat_fake(dev_fn: Any = add_note) -> FakeRuntimeAdapter:
    return FakeRuntimeAdapter(developer_fn=dev_fn, reviewer_outputs=[OK], tester_outputs=[OK])


def tree_fake(dev_fn: Any = add_note) -> FakeRuntimeAdapter:
    return FakeRuntimeAdapter(
        planner_outputs=[PLAN],
        analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
        developer_fn=dev_fn,
        reviewer_outputs=[OK],
        tester_outputs=[OK],
    )


def run_flat(repo: Path, fake: FakeRuntimeAdapter, task_plan: dict[str, Any] = FLAT_PLAN) -> dict:
    task_file = repo / "flat_task.json"
    task_file.write_text(json.dumps(task_plan), encoding="utf-8")
    return run_pipeline_start(repo_root=repo, adapter=fake, quick=True, task_file=task_file)


def run_tree(repo: Path, fake: FakeRuntimeAdapter) -> dict[str, Any]:
    run_id = run_pipeline_start(repo_root=repo, adapter=fake, goal="note")["run_id"]
    return run_pipeline_continue(repo, fake, run_id, decision_yes=True)


def loop_calls(fake: FakeRuntimeAdapter) -> list[tuple[str, bool]]:
    """Only the attempt loop's own calls, ignoring a tree run's Planner/Analyzer calls."""
    return [
        (c["role"], c["resume"])
        for c in fake.calls
        if c["role"] in {"developer", "reviewer", "tester"}
    ]


class SharedHelperIdentityTests(unittest.TestCase):
    def test_both_build_phases_call_the_same_run_attempt_loop_function(self) -> None:
        spy = mock.Mock(wraps=pipeline._run_attempt_loop)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            pipeline, "_run_attempt_loop", spy
        ):
            repo = init_mini_repo(Path(tmp))
            flat_state = run_flat(repo, flat_fake())
            tree_state = run_tree(repo, tree_fake())
            # both call sites resolved the shared name to the exact same function object
            self.assertIs(
                pipeline._execute_build_phase.__globals__["_run_attempt_loop"], spy
            )
            self.assertIs(
                pipeline._execute_tree_build_phase.__globals__["_run_attempt_loop"], spy
            )

        self.assertEqual(flat_state["status"], "DONE")
        self.assertEqual(tree_state["status"], "DONE")
        self.assertEqual(spy.call_count, 2)


class IdenticalCallSequenceTests(unittest.TestCase):
    def test_flat_and_equivalent_tree_run_produce_the_same_role_and_resume_sequence(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            flat = flat_fake()
            flat_state = run_flat(repo, flat)
            tree = tree_fake()
            tree_state = run_tree(repo, tree)

        self.assertEqual(flat_state["status"], "DONE")
        self.assertEqual(tree_state["status"], "DONE")
        expected = [("developer", False), ("reviewer", False), ("tester", False)]
        self.assertEqual(loop_calls(flat), expected)
        self.assertEqual(loop_calls(tree), expected)


class MaxFixTriesExhaustionTests(unittest.TestCase):
    def test_flat_task_stops_with_partial_work_when_checks_never_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            fake = FakeRuntimeAdapter(developer_fn=break_payroll)
            state = run_flat(repo, fake, BAD_TASK)
            self.assertEqual(state["status"], "STOPPED")
            self.assertEqual(state["tries"], 3)
            patch = repo / "pipeline-runs" / "developer" / state["run_id"] / "diff.patch"
            self.assertIn("0.0", patch.read_text(encoding="utf-8"))

    def test_trees_last_task_stops_with_partial_work_when_checks_never_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            fake = FakeRuntimeAdapter(
                planner_outputs=[wrap_as_tree(BAD_TASK)],
                analyzer_outputs=[{"approved": True, "blockers": [], "notes": []}],
                developer_fn=break_payroll,
            )
            run_id = run_pipeline_start(repo_root=repo, adapter=fake, goal="payroll")["run_id"]
            state = run_pipeline_continue(repo, fake, run_id, decision_yes=True)
            self.assertEqual(state["status"], "STOPPED")
            self.assertEqual(state["tries"], 3)
            patch = repo / "pipeline-runs" / "developer" / state["run_id"] / "diff.patch"
            self.assertIn("0.0", patch.read_text(encoding="utf-8"))


class OutOfScopePauseTests(unittest.TestCase):
    def test_flat_run_pauses_at_waiting_for_scope_on_an_out_of_scope_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            fake = flat_fake(add_note_and_extra)
            state = run_flat(repo, fake)
        self.assertEqual(state["status"], "WAITING_FOR_SCOPE", state.get("findings"))
        self.assertEqual(state["out_of_scope"], ["EXTRA.md"])
        self.assertEqual([c["role"] for c in fake.calls].count("developer"), 1)

    def test_tree_run_pauses_at_waiting_for_scope_on_an_out_of_scope_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_mini_repo(Path(tmp))
            fake = tree_fake(add_note_and_extra)
            state = run_tree(repo, fake)
        self.assertEqual(state["status"], "WAITING_FOR_SCOPE", state.get("findings"))
        self.assertEqual(state["out_of_scope"], ["EXTRA.md"])
        self.assertEqual([c["role"] for c in fake.calls].count("developer"), 1)


if __name__ == "__main__":
    unittest.main()
